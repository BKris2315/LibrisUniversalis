"""Run Higgs TTS 3 with the building blocks that Transformers has for it.

Boson AI publishes the weights without code for Transformers. The model is a
Qwen3 text model that reads and writes the codes of the Higgs audio tokenizer,
eight for each frame of 40 ms. This file runs under the Book2Speech interpreter.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np
    import torch

RATE = 24000
FRAMES_PER_SECOND = 25
BOOKS = 8
ENTRIES = 1026  # Codes in each book, with the two marks below.
BEGIN, END = 1024, 1025
TEXT = "tied.embedding.text_embedding.weight"
AUDIO = "tied.embedding.modality_embeddings.0.embedding.weight"
CODEC = "tied.embedding.modality_embeddings.0.model."
# Settings of Boson's audio tokenizer that differ from those in Transformers.
ACOUSTIC = {
    "model_type": "dac",
    "encoder_hidden_size": 64,
    "decoder_hidden_size": 1024,
    "hidden_size": 256,
    "downsampling_ratios": [8, 5, 4, 2, 3],
    "upsampling_ratios": [8, 5, 4, 2, 3],
    "hop_length": RATE // FRAMES_PER_SECOND,
}


def delay(codes: torch.Tensor) -> torch.Tensor:
    """Shift each book one frame later than the one before it.

    Args:
        codes: Frames by books.
    """
    import torch

    frames = len(codes)
    result = torch.full((frames + BOOKS - 1, BOOKS), END, dtype=torch.long)
    for book in range(BOOKS):
        result[:book, book] = BEGIN
        result[book : book + frames, book] = codes[:, book]
    return result


def undelay(rows: torch.Tensor) -> torch.Tensor:
    """Undo ``delay``."""
    import torch

    frames = len(rows) - BOOKS + 1
    return torch.stack([rows[b : b + frames, b] for b in range(BOOKS)], dim=1)


def packed(weight: torch.Tensor) -> Any:
    """Return a linear layer that keeps its weights in 8 bits instead of 16."""
    import torch

    class Packed(torch.nn.Module):
        def __init__(self, steps: torch.Tensor, scale: torch.Tensor) -> None:
            super().__init__()
            self.steps, self.scale = steps, scale

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            full = self.steps.to(x.dtype) * self.scale.to(x.dtype)
            return torch.nn.functional.linear(x, full)

    scale = (weight.abs().amax(dim=1, keepdim=True).float() / 127).clamp(min=1e-12)
    return Packed((weight / scale).round().to(torch.int8), scale)


class Higgs:
    """The speech model and its audio tokenizer on one device."""

    def __init__(self, folder: str, device: str, small: bool = False) -> None:
        """Load the weights straight to the device, without a copy in memory.

        Args:
            folder: Where the model files are.
            device: A PyTorch device.
            small: Keep the weights in 8 bits and the audio tokenizer on the
                processor. This halves the memory and is slower.
        """
        import torch
        from safetensors import safe_open
        from tokenizers import Tokenizer
        from transformers import (
            HiggsAudioV2TokenizerConfig,
            HiggsAudioV2TokenizerModel,
            Qwen3Config,
            Qwen3Model,
        )

        path = Path(folder)
        self.device = device
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        settings = json.loads((path / "config.json").read_text(encoding="utf-8"))
        config = Qwen3Config(**settings["text_config"])
        config._attn_implementation = "sdpa"
        with torch.device("meta"):
            self.body = Qwen3Model(config)
        # These tables are computed, not loaded.
        rotary = type(self.body.rotary_emb)
        self.body.rotary_emb = rotary(config=config).to(device)
        self.codec = HiggsAudioV2TokenizerModel(
            HiggsAudioV2TokenizerConfig(
                acoustic_model_config=ACOUSTIC,
                target_bandwidths=[0.5, 1, 1.5, 2],  # The last means eight books.
            )
        )
        body, codec = {}, {}
        # Older cards compute faster in 32 bits, and small ones are often old.
        dtype = torch.float32 if small else torch.bfloat16
        with safe_open(str(path / "model.safetensors"), "pt", device=device) as file:
            for name in file.keys():
                if name.startswith("body.") and small and "proj." in name:
                    layer, _, part = (
                        name.removeprefix("body.")
                        .rpartition(".weight")[0]
                        .rpartition(".")
                    )
                    setattr(
                        self.body.get_submodule(layer),
                        part,
                        packed(file.get_tensor(name)),
                    )
                elif name.startswith("body."):
                    tensor = file.get_tensor(name)
                    body[name.removeprefix("body.")] = tensor.to(dtype)
                elif name.startswith(CODEC):
                    tensor = file.get_tensor(name)
                    codec[name.removeprefix(CODEC)] = tensor.float()
            self.audio = file.get_tensor(AUDIO).to(dtype)
        # Only the prompt needs the large text table, so it stays off the card.
        with safe_open(str(path / "model.safetensors"), "pt", device="cpu") as file:
            body["embed_tokens.weight"] = file.get_tensor(TEXT)
        self.body.load_state_dict(body, assign=True)
        missing = self.codec.load_state_dict(codec, strict=False).missing_keys
        if missing:
            raise RuntimeError(f"The Higgs model file lacks {missing[0]}.")
        self.body.eval()
        # The tokenizer runs once for each passage, which a processor can do too.
        self.codec.to("cpu" if small else device).eval()
        self.offsets = torch.arange(BOOKS, device=device) * ENTRIES

    def register_forward_pre_hook(self, hook: Callable[..., object]) -> Any:
        """Call a function before each frame."""
        return self.body.register_forward_pre_hook(hook)

    def encode(self, samples: np.ndarray, rate: int) -> torch.Tensor:
        """Return the delayed codes of a recording."""
        import torch
        from torchaudio.functional import resample

        audio = torch.as_tensor(samples, dtype=torch.float32)
        audio = resample(audio, rate, RATE).to(self.codec.device)
        with torch.inference_mode():
            codes = self.codec.encode(audio[None, None]).audio_codes[0]
        return delay(codes.T.cpu())

    def frames(self, rows: torch.Tensor) -> torch.Tensor:
        """Return what the text model reads for rows of codes."""
        from torch.nn.functional import embedding

        return embedding(rows.to(self.device) + self.offsets, self.audio).sum(dim=-2)

    def prompt(
        self, text: str, recording: torch.Tensor | None, words: str
    ) -> torch.Tensor:
        """Return the input that asks for a text in the voice of a recording."""
        import torch

        def read(text: str) -> torch.Tensor:
            ids = self.tokenizer.encode(text, add_special_tokens=False).ids
            found = self.body.embed_tokens(torch.tensor(ids, dtype=torch.long))
            return found.to(self.device, self.audio.dtype)

        if recording is None:
            parts = [read("<|tts|>")]
        else:
            parts = [
                read(f"<|tts|><|ref_text|>{words}<|ref_audio|>"),
                self.frames(recording),
            ]
        return torch.cat([*parts, read(f"<|text|>{text}<|audio|>")])[None]

    def generate(
        self,
        text: str,
        recording: torch.Tensor | None = None,
        words: str = "",
        seconds: float = 30,
        seed: int = 1,
    ) -> np.ndarray:
        """Return the samples of a spoken text at 24 kHz.

        Args:
            text: What to say. It may contain control tags.
            recording: Codes of the voice to copy, from ``encode``.
            words: What is said in the recording.
            seconds: Stop here if the model does not find the end.
            seed: Other numbers give other takes.
        """
        import torch

        chance = torch.Generator(self.device).manual_seed(seed)
        rows: list[torch.Tensor] = []
        ending = None
        with torch.inference_mode():
            given, past = self.prompt(text, recording, words), None
            while len(rows) < seconds * FRAMES_PER_SECOND + BOOKS:
                state = self.body(
                    inputs_embeds=given, past_key_values=past, use_cache=True
                )
                past = state.past_key_values
                scores = state.last_hidden_state[0, -1] @ self.audio.T
                # Boson recommends these settings for copied voices.
                best = (scores.float().view(BOOKS, ENTRIES) / 0.8).topk(50)
                pick = torch.multinomial(best.values.softmax(-1), 1, generator=chance)
                row = best.indices.gather(1, pick)[:, 0]
                row[len(rows) + 1 :] = BEGIN
                rows.append(row)
                if ending is None:
                    if len(rows) > BOOKS and row[0] == END:
                        ending = len(rows) + BOOKS - 2
                if ending is not None and len(rows) >= ending:
                    break
                given = self.frames(row[None])[None]
            codes = undelay(torch.stack(rows)).clamp(max=BEGIN - 1)
            sound = self.codec.decode(codes.T[None].to(self.codec.device)).audio_values
        return sound.flatten().float().cpu().numpy()
