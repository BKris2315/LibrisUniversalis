"""Run Higgs TTS 3 with the building blocks that Transformers has for it.

Boson AI publishes the weights without code for Transformers. The model is a
Qwen3 text model that reads and writes the codes of the Higgs audio tokenizer,
eight for each frame of 40 ms. This file runs under the Book2Speech interpreter.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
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
MOST = 10  # Passages at once. More would save little time for each.
PATIENCE = 50  # Passages to say until more at once are tried again.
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
            # Scaling the result instead of the weights halves the time.
            result = torch.nn.functional.linear(x, self.steps.to(x.dtype))
            return result * self.scale

    scale = (weight.abs().amax(dim=1, keepdim=True).float() / 127).clamp(min=1e-12)
    return Packed((weight / scale).round().to(torch.int8), scale[:, 0])


def attend(
    module: Any,
    query: torch.Tensor,
    key: torch.Tensor,
    value: torch.Tensor,
    attention_mask: torch.Tensor | None,
    scaling: float,
    **_: object,
) -> tuple[torch.Tensor, None]:
    """Compute attention without a copy of the memory for every head.

    Four heads share each key and value. Transformers repeats these for the heads
    if there is a mask, which takes longer the more has been said. With one new
    frame, the heads that share a key can pass for four frames of one head.
    """
    from torch.nn.functional import scaled_dot_product_attention

    count, heads, frames, size = query.shape
    if frames == 1:
        query = query.reshape(count, key.shape[1], -1, size)
        result = scaled_dot_product_attention(
            query, key, value, attn_mask=attention_mask, scale=scaling
        ).reshape(count, heads, 1, size)
    else:
        result = scaled_dot_product_attention(
            query,
            key,
            value,
            attn_mask=attention_mask,
            is_causal=attention_mask is None,
            scale=scaling,
            enable_gqa=True,
        )
    return result.transpose(1, 2), None


def text_model(settings: dict[str, Any]) -> Any:
    """Return the text model, before its weights are loaded.

    Args:
        settings: Arguments of ``Qwen3Config``.
    """
    from transformers import AttentionInterface, Qwen3Config, Qwen3Model

    AttentionInterface.register("libris", attend)
    config = Qwen3Config(**settings)
    config._attn_implementation = "libris"
    return Qwen3Model(config)


@dataclass(eq=False)
class Line:
    """A text to say and how to say it.

    Attributes:
        text: It may contain control tags.
        recording: Codes of the voice to copy, from ``Higgs.encode``.
        words: What is said in the recording.
        seconds: Stop here if the model does not find the end.
        seed: Other numbers give other takes.
        gone: Tells whether nobody needs it any more.
        frames: How much of it has been said.
    """

    text: str
    recording: torch.Tensor | None = None
    words: str = ""
    seconds: float = 30
    seed: int = 1
    gone: Callable[[], bool] = lambda: False
    frames: int = 0


@dataclass(eq=False)
class Passage:
    """A line that is being said."""

    line: Line
    length: int  # Columns that it fills in the memory.
    state: torch.Tensor  # What the text model says about the next row.
    chance: torch.Generator
    rows: list[torch.Tensor] = field(default_factory=list)
    ending: int | None = None  # The number of rows, once it is known.

    def add(self, row: torch.Tensor, first: int) -> bool:
        """Keep a row whose first code is known. Return whether it is the last."""
        self.rows.append(row)
        self.line.frames = count = len(self.rows)
        if self.ending is None and count > BOOKS and first == END:
            self.ending = count + BOOKS - 2
        limit = self.line.seconds * FRAMES_PER_SECOND + BOOKS
        return count >= (limit if self.ending is None else min(limit, self.ending))


class Memory:
    """What the text model remembers of each passage, in a row for each.

    The caches in Transformers need passages of the same length, and copy
    everything at every step. Here a passage can end and another one can take its
    row while the others go on. Numbers of 32 bits are kept in 16, which changes
    the speech less than rounding the weights does and leaves room for more rows.
    """

    STEP = 128  # Columns to add at a time.

    def __init__(self, config: Any, like: torch.Tensor) -> None:
        """Start empty, on the device of a tensor that the model computes with."""
        import torch

        if like.dtype == torch.float32:
            like = like.new_empty(0, dtype=torch.float16)
        shape = (2, 0, config.num_key_value_heads, 0, config.head_dim)
        self.layers = [like.new_empty(shape)] * config.num_hidden_layers
        self.row: int | None = None  # The only row to fill.
        self.known = 0  # Columns of this row that are filled already.
        self.columns = like  # Where each row goes on, if there is no such row.
        self.longest = 0

    def reserve(self, rows: int, columns: int) -> None:
        """Make room, and keep what is there."""
        columns = -(-columns // self.STEP) * self.STEP
        for i, old in enumerate(self.layers):
            if old.shape[1] < rows or old.shape[3] < columns:
                width = max(columns, old.shape[3])
                # Stray numbers could be infinite, which no mask can hide.
                new = old.new_zeros(2, rows, old.shape[2], width, old.shape[4])
                kept = min(rows, old.shape[1])
                new[:, :kept, :, : old.shape[3]] = old[:, :kept]
                self.layers[i] = new

    def cut(self, rows: int) -> None:
        """Give back the space of all but the first rows."""
        for i in range(len(self.layers)):
            device = self.layers[i].device
            # The graphics card may have no space left for a second copy.
            self.layers[i] = self.layers[i][:, :rows].cpu()
            self.layers[i] = self.layers[i].to(device)

    def move(self, source: int, target: int) -> None:
        """Copy a row over another one."""
        for layer in self.layers:
            layer[:, target] = layer[:, source]

    def take(self, row: int, columns: int) -> list[torch.Tensor]:
        """Return a copy of the start of a row, in normal memory."""
        return [
            layer[:, row, :, :columns].to("cpu", copy=True) for layer in self.layers
        ]

    def put(self, row: int, start: list[torch.Tensor]) -> None:
        """Write what ``take`` returned to the start of a row."""
        for layer, part in zip(self.layers, start):
            layer[:, row, :, : part.shape[2]] = part.to(layer.device)

    def update(
        self, keys: torch.Tensor, values: torch.Tensor, layer: int, *_: object
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Add to a layer and return all of it, as Transformers asks for it."""
        import torch

        store = self.layers[layer]
        new = torch.stack((keys, values)).to(store.dtype)
        if self.row is not None:
            end = self.known + new.shape[3]
            store[:, self.row, :, self.known : end] = new[:, 0]
            known = store[:, self.row, None, :, :end].to(keys.dtype)
            return known[0], known[1]
        rows = torch.arange(len(keys), device=keys.device)
        store[:, rows, :, self.columns] = new[:, :, :, 0].transpose(0, 1)
        known = store[:, : len(keys), :, : self.longest].to(keys.dtype)
        return known[0], known[1]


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
        )

        path = Path(folder)
        self.device = device
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        settings = json.loads((path / "config.json").read_text(encoding="utf-8"))
        with torch.device("meta"):
            self.body = text_model(settings["text_config"])
        # These tables are computed, not loaded.
        rotary = type(self.body.rotary_emb)
        self.body.rotary_emb = rotary(config=self.body.config).to(device)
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
        # What the text model remembers of each recording that it has read.
        self.voices: dict[tuple[str, bytes], list[torch.Tensor]] = {}
        self.pace = 0.0  # Seconds for the next frame of all passages together.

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

    def embed(self, text: str) -> torch.Tensor:
        """Return what the text model reads for a text."""
        import torch

        ids = self.tokenizer.encode(text, add_special_tokens=False).ids
        found = self.body.embed_tokens(torch.tensor(ids, dtype=torch.long))
        return found.to(self.device, self.audio.dtype)

    def prompt(
        self, text: str, recording: torch.Tensor | None, words: str
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Return the input that asks for a text in the voice of a recording.

        The first part is about the voice and the second about the text.
        """
        import torch

        voice = self.embed("<|tts|>")
        if recording is not None:
            voice = torch.cat(
                [
                    self.embed(f"<|tts|><|ref_text|>{words}<|ref_audio|>"),
                    self.frames(recording),
                ]
            )
        return voice, self.embed(f"<|text|>{text}<|audio|>")

    def listen(
        self, given: torch.Tensor, memory: Memory, row: int, known: int
    ) -> torch.Tensor:
        """Read a part of a prompt into a row of the memory.

        Args:
            given: The part.
            memory: It has room for the part.
            row: Where to remember it.
            known: The length of the parts before it, which are in the row.

        Returns:
            What the text model says about the row of codes that comes next.
        """
        import torch

        memory.row, memory.known = row, known
        count, end = len(given), known + len(given)
        mask = None
        if known:
            mask = torch.ones(count, end, dtype=torch.bool, device=self.device)
            mask = mask.tril(known)[None, None]
        states = self.body(
            inputs_embeds=given[None],
            attention_mask={"full_attention": mask},
            position_ids=torch.arange(known, end, device=self.device)[None],
            past_key_values=memory,
            use_cache=True,
        )
        return states.last_hidden_state[0, -1]

    def start(self, line: Line, memory: Memory, row: int) -> Passage:
        """Read the prompt of a line into a row of the memory.

        The other passages wait in the meantime. Most of a prompt is the recording
        of the voice, so that is read only once.
        """
        import torch

        recording = line.recording
        key = line.words, b"" if recording is None else recording.numpy().tobytes()
        with torch.inference_mode():
            voice, text = self.prompt(line.text, recording, line.words)
            known, length = len(voice), len(voice) + len(text)
            memory.reserve(row + 1, length + 1)
            if key in self.voices:
                memory.put(row, self.voices[key])
            else:
                self.listen(voice, memory, row, 0)
                self.voices[key] = memory.take(row, known)
            state = self.listen(text, memory, row, known)
        chance = torch.Generator(self.device).manual_seed(line.seed)
        return Passage(line, length, state, chance)

    def choose(self, passages: Sequence[Passage]) -> torch.Tensor:
        """Draw the next row of codes for each passage."""
        import torch

        with torch.inference_mode():
            scores = torch.stack([p.state for p in passages]) @ self.audio.T
            # Boson recommends these settings for copied voices.
            best = (scores.float().view(-1, BOOKS, ENTRIES) / 0.8).topk(50)
            # Each passage has its own dice, so its neighbors do not matter.
            picks = torch.stack(
                [
                    torch.multinomial(chances, 1, generator=p.chance)
                    for p, chances in zip(passages, best.values.softmax(-1))
                ]
            )
            rows = best.indices.gather(2, picks)[:, :, 0]
            for p, row in zip(passages, rows):
                row[len(p.rows) + 1 :] = BEGIN
        return rows

    def step(self, passages: Sequence[Passage], memory: Memory) -> None:
        """Let the text model read the last row of each passage."""
        import torch

        with torch.inference_mode():
            memory.longest = max(p.length for p in passages) + 1
            memory.reserve(len(passages), memory.longest)
            memory.row = None
            memory.columns = torch.tensor(
                [p.length for p in passages], device=self.device
            )
            mask = None
            if len(passages) > 1:
                columns = torch.arange(memory.longest, device=self.device)
                mask = (columns <= memory.columns[:, None])[:, None, None]
            states = self.body(
                inputs_embeds=self.frames(torch.stack([p.rows[-1] for p in passages]))[
                    :, None
                ],
                attention_mask={"full_attention": mask},
                position_ids=memory.columns[:, None],
                past_key_values=memory,
                use_cache=True,
            ).last_hidden_state[:, 0]
        for p, state in zip(passages, states):
            p.state = state
            p.length += 1

    def room(self, columns: int) -> int:
        """Return how many passages of a length fit on the graphics card.

        Args:
            columns: Tokens of the prompt and frames of the speech together.
        """
        import torch

        if not str(self.device).startswith("cuda"):
            return 1
        config = self.body.config
        # Keys and values of 16 bits.
        row = 2 * config.num_hidden_layers * config.num_key_value_heads
        row *= config.head_dim * 2 * columns
        free = torch.cuda.mem_get_info()[0]
        free += torch.cuda.memory_reserved() - torch.cuda.memory_allocated()
        # The audio tokenizer needs more than the steps of the text model.
        spare = 0.5e9 if self.codec.device.type == "cpu" else 1.5e9
        return max(1, min(MOST, int((free - spare) / row)))

    def run(
        self, following: Callable[[], Line | None], width: int, columns: int = 0
    ) -> Iterator[tuple[Line, torch.Tensor]]:
        """Say several lines at once, which takes hardly longer than one.

        Args:
            following: Returns the next line, or None if there is none for now.
            width: How many lines to say at once. If the graphics card runs out of
                memory, fewer are said at once for a while.
            columns: What was given to ``room``. Memory that is taken at once does
                not fall to pieces.

        Yields:
            Each line with its codes, as soon as it is finished. Lines that are
            gone are left out.
        """
        import torch

        most, calm = width, 0
        while True:
            memory = Memory(self.body.config, self.audio)
            try:
                with torch.inference_mode():
                    memory.reserve(width, columns)
                break
            except torch.cuda.OutOfMemoryError:
                if width == 1:
                    raise
                width -= 1
        passages: list[Passage] = []
        postponed: list[Line] = []

        def leave(i: int) -> Passage:
            """Take a passage out, and let the last one have its row."""
            passage, last = passages[i], passages.pop()
            if passage is not last:
                passages[i] = last
                with torch.inference_mode():
                    memory.move(len(passages), i)
            return passage

        then = 0.0
        while True:
            for i in reversed(range(len(passages))):
                if passages[i].line.gone():
                    leave(i)
            while len(passages) < width:
                line = postponed.pop() if postponed else following()
                if line is None:
                    break
                if line.gone():
                    continue
                then = 0.0
                try:
                    passages.append(self.start(line, memory, len(passages)))
                except torch.cuda.OutOfMemoryError:
                    if not passages:
                        raise
                    postponed.append(line)
                    width, calm = len(passages), 0
                    with torch.inference_mode():
                        memory.cut(width)
            if not passages:
                return
            rows = self.choose(passages)
            firsts = rows[:, 0].tolist()
            now = time.monotonic()
            if then:  # No prompt was read in the meantime.
                self.pace += (now - then - self.pace) * (0.1 if self.pace else 1)
            then = now
            over = [p.add(*row) for p, *row in zip(passages, rows, firsts)]
            for i in reversed(range(len(passages))):
                if over[i]:
                    done = leave(i)
                    codes = undelay(torch.stack(done.rows)).clamp(max=BEGIN - 1)
                    yield done.line, codes
                    calm += 1
                    if calm == PATIENCE:
                        # Whatever took the memory may be closed by now.
                        width, calm = most, 0
            while passages:
                try:
                    self.step(passages, memory)
                    break
                except torch.cuda.OutOfMemoryError:
                    if len(passages) == 1:
                        raise
                # Say the newest one again later. Little of it is lost.
                newest = min(passages, key=lambda p: len(p.rows))
                postponed.append(newest.line)
                leave(passages.index(newest))
                width, calm = len(passages), 0
                with torch.inference_mode():
                    memory.cut(width)
                torch.cuda.empty_cache()

    def sound(self, codes: torch.Tensor) -> np.ndarray:
        """Return the samples for the codes of a passage."""
        import torch

        with torch.inference_mode():
            sound = self.codec.decode(codes.T[None].to(self.codec.device)).audio_values
        return sound.flatten().float().cpu().numpy()

    def generate(
        self,
        text: str,
        recording: torch.Tensor | None = None,
        words: str = "",
        seconds: float = 30,
        seed: int = 1,
    ) -> np.ndarray:
        """Return the samples of one spoken ``Line`` at 24 kHz."""
        lines = [Line(text, recording, words, seconds, seed)]
        ((_, codes),) = self.run(lambda: lines.pop() if lines else None, 1)
        return self.sound(codes)
