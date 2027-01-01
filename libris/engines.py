"""OmniVoice and Zonos3 Mini as narrators for live reading.

Like ``live.py`` this runs under the Book2Speech Python interpreter, which holds
the packages. Both engines speak languages that Kokoro lacks, such as Hungarian.
"""

from __future__ import annotations

import functools
import gc
import importlib.metadata
import json
import re
import shutil
import sys
import threading
from collections.abc import Callable
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

if __package__:
    from .narrators import language
else:
    from narrators import language

# Designed OmniVoice narrators live here, so a voice stays the same person.
NARRATORS = Path.home() / ".libris" / "narrators"
# Voices saved in Book2Speech carry this mark before their name.
SAVED = "@"

Gone = Callable[[], bool]


class Cancelled(Exception):
    """The reader no longer waits for this passage."""


class Downloading(Exception):
    """The model is still on its way. The message tells the reader so."""


def saved_voices() -> list[str]:
    """Return the names of the narrators saved in Book2Speech."""
    try:
        from src.voices import list_voices

        return list_voices()
    except (ImportError, OSError):
        return []


def saved_clip(name: str) -> tuple[Path, str]:
    """Return the recording and transcript of a saved Book2Speech narrator."""
    from src.voices import voice_files

    return voice_files(name)


class Engine:
    """One speech model with its voices, download and time on the graphics card."""

    key: str
    label: str
    repo: str
    revision: str | None = None
    size: str
    # Languages the engine speaks. None stands for any.
    languages: frozenset[str] | None = None

    def __init__(self) -> None:
        """Prepare an engine without loading anything."""
        self.fetching: threading.Thread | None = None
        self.failure = ""

    def installed(self) -> bool:
        """Tell whether the packages for this engine are present."""
        raise NotImplementedError

    def built_in(self) -> dict[str, dict[str, str]]:
        """Return the label and native language of each voice by its name."""
        raise NotImplementedError

    def voices(self) -> dict[str, dict[str, str]]:
        """Return every voice by ID, with the narrators saved in Book2Speech."""
        saved = {
            SAVED + name: {
                "label": name + " · saved",
                "lang": language(saved_clip(name)[0]),
            }
            for name in saved_voices()
        }
        return {
            f"{self.key}:{name}": info
            for name, info in {**self.built_in(), **saved}.items()
        }

    def folder(self) -> str | None:
        """Find the downloaded model without using the network."""
        from huggingface_hub import snapshot_download

        # Book2Speech may keep its models in a folder of its own.
        places: list[str | None] = [None]
        source = find_spec("src")
        if source and source.origin:
            own = Path(source.origin).parents[1] / ".hf-cache" / "hub"
            places.append(str(own))
        for place in places:
            try:
                path = snapshot_download(
                    self.repo,
                    revision=self.revision,
                    cache_dir=place,
                    local_files_only=True,
                )
            except Exception:  # Not in this cache.
                continue
            if (Path(path) / "model.safetensors").exists():
                return path
        return None

    def suits(self) -> bool:
        """Guess quickly whether this computer can run the engine."""
        return True

    def check(self) -> None:
        """Raise an error if this computer cannot run the engine."""

    def model_folder(self) -> str:
        """Return the model folder, or start its download.

        Raises:
            Downloading: Until the download is complete.
            RuntimeError: If the download failed. The next call tries again.
        """
        if self.fetching is None or not self.fetching.is_alive():
            if self.failure:
                message, self.failure = self.failure, ""
                raise RuntimeError(message)
            path = self.folder()
            if path:
                return path
            self.check()
            self.fetching = threading.Thread(target=self.fetch, daemon=True)
            self.fetching.start()
        raise Downloading(f"Downloading {self.label} · {self.size}, only once…")

    def fetch(self) -> None:
        """Download the model into the Hugging Face cache."""
        from huggingface_hub import snapshot_download

        try:
            snapshot_download(self.repo, revision=self.revision)
            if not self.folder():
                raise RuntimeError("The model file is missing.")
        except Exception as exc:
            self.failure = (
                f"The {self.label} download stopped. Press Play to go on. {exc}"
            )

    def identity(self, voice: str, lang: str) -> str:
        """Return a text that changes whenever the voice would sound different."""
        if voice.startswith(SAVED):
            return str(saved_clip(voice[1:])[0].stat().st_mtime_ns)
        return self.revision or ""

    def speak(
        self, text: str, voice: str, lang: str, quick: bool, gone: Gone
    ) -> tuple[np.ndarray, int]:
        """Return the samples and sampling rate of a spoken passage."""
        raise NotImplementedError

    def loaded(self) -> bool:
        """Tell whether the model is in memory."""
        return "model" in self.__dict__

    def release(self) -> None:
        """Unload the model."""


def watch(module: Any, gone: Gone) -> Any:
    """Stop a model between two steps once nobody waits for its result."""

    def step(*_: object) -> None:
        if gone():
            raise Cancelled

    return module.register_forward_pre_hook(step)


def spoken_length(text: str) -> float:
    """Estimate how many seconds a text takes to say.

    Chinese, Japanese and Korean characters take longer than letters.
    """
    letters = sum(3 if c >= "\u2e80" else 1 for c in text if not c.isspace())
    return letters / 12


def spell_numbers(text: str, lang: str) -> str:
    """Write whole numbers as words, for models that were trained on words."""
    try:
        from num2words import num2words

        num2words(1, lang=lang)
    except (ImportError, NotImplementedError):
        return text
    text = re.sub(r"(?<=\d)[.,\u00a0\u202f](?=\d{3}(?!\d))", "", text)

    def spell(match: re.Match[str]) -> str:
        number = int(match.group())
        year = lang == "en" and 1100 <= number < 2100
        return num2words(number, lang=lang, to="year" if year else "cardinal")

    return re.sub(r"\d{1,15}", spell, text)


def free_memory() -> None:
    """Return unused graphics memory to the driver."""
    gc.collect()
    torch = sys.modules.get("torch")
    if torch and torch.cuda.is_available():
        torch.cuda.empty_cache()


class OmniVoice(Engine):
    """OmniVoice through the adapter in Book2Speech. Needs a graphics card."""

    key = "omni"
    label = "OmniVoice"
    repo = "k2-fsa/OmniVoice"
    size = "3.3 GB"
    # Half the usual 32 steps sound the same to a speech recognizer. A quarter
    # is for passages that are needed at once.
    STEPS = 16
    QUICK_STEPS = 8

    def installed(self) -> bool:
        """Tell whether OmniVoice and its Book2Speech adapter are present."""
        try:
            return bool(find_spec("omnivoice") and find_spec("src.omni"))
        except ImportError:
            return False

    def built_in(self) -> dict[str, dict[str, str]]:
        """Return the narrators OmniVoice can design."""
        return {
            style: {"label": label, "lang": ""}
            for style, label in (
                ("female", "Female"),
                ("female, low pitch", "Female · low"),
                ("male", "Male"),
                ("male, low pitch", "Male · low"),
            )
        }

    def suits(self) -> bool:
        """Look for an NVIDIA driver, since loading PyTorch would take seconds."""
        return shutil.which("nvidia-smi") is not None

    def check(self) -> None:
        """Require a graphics card. A processor is five to ten times too slow."""
        import torch

        if not torch.cuda.is_available():
            raise RuntimeError(
                "OmniVoice needs an NVIDIA graphics card to read live. Choose another "
                "voice, or make a recording under Audio in the library."
            )

    def narrator_file(self, voice: str, lang: str) -> Path:
        """Return where a designed narrator is kept."""
        return NARRATORS / f"{lang}-{re.sub(r'[^a-z]+', '-', voice)}.pt"

    def identity(self, voice: str, lang: str) -> str:
        """Return a text that changes whenever the voice would sound different."""
        if voice.startswith(SAVED):
            return super().identity(voice, lang)
        path = self.narrator_file(voice, lang)
        return str(path.stat().st_mtime_ns) if path.exists() else ""

    @functools.cached_property
    def model(self) -> Any:
        """Load the model. Book2Speech picks the precision for the card."""
        path = self.model_folder()
        self.check()
        from src.omni import load_model

        return load_model(path, None)

    @functools.cached_property
    def prompts(self) -> dict[tuple[str, str, str], Any]:
        """Return the narrators in use by voice, language and identity."""
        return {}

    def design(
        self, text: str, style: str, lang: str, speed: float = 1.0
    ) -> tuple[np.ndarray, int]:
        """Return a recording of a new person who matches a description."""
        samples = self.model.generate(
            text=text, instruct=style, language=lang, num_step=32, speed=speed
        )[0]
        return samples, self.model.sampling_rate

    def narrator(self, voice: str, lang: str, text: str) -> Any:
        """Return the voice prompt, and design a new narrator the first time."""
        import torch
        from omnivoice.models.omnivoice import VoiceClonePrompt

        # A narrator that was recorded again or deleted has a new identity.
        key = (voice, lang, self.identity(voice, lang))
        if key in self.prompts:
            return self.prompts[key]
        path = self.narrator_file(voice, lang)
        if voice.startswith(SAVED):
            from src.reference import VoiceReference

            clip, transcript = saved_clip(voice[1:])
            audio, rate = VoiceReference.from_path(clip, transcript).decode()
        elif path.exists():
            self.prompts[key] = VoiceClonePrompt.load(str(path))
            return self.prompts[key]
        else:
            from src.omni import SAMPLES

            # Without a sample sentence the first words of the passage serve.
            transcript = SAMPLES.get(lang) or text[:140].rpartition(" ")[0] or text
            audio, rate = self.design(transcript, voice, lang)
        with torch.inference_mode():
            prompt = self.model.create_voice_clone_prompt(
                ref_audio=(torch.as_tensor(audio), rate), ref_text=transcript
            )
        if not voice.startswith(SAVED):
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            prompt.save(str(temp))
            temp.replace(path)
            key = (voice, lang, self.identity(voice, lang))
        self.prompts[key] = prompt
        return prompt

    def speak(
        self, text: str, voice: str, lang: str, quick: bool, gone: Gone
    ) -> tuple[np.ndarray, int]:
        """Return the samples and sampling rate of a spoken passage."""
        if lang not in ("en", "zh"):  # It misreads digits in other languages.
            text = spell_numbers(text, lang)
        hook = watch(self.model, gone)
        try:
            audio = self.model.generate(
                text=text,
                voice_clone_prompt=self.narrator(voice, lang, text),
                language=lang,
                num_step=self.QUICK_STEPS if quick else self.STEPS,
            )[0]
        finally:
            hook.remove()
        return audio, self.model.sampling_rate

    def release(self) -> None:
        """Unload the model."""
        if self.__dict__.pop("model", None):
            from src.omni import load_model

            load_model.cache_clear()
        self.__dict__.pop("prompts", None)


class Zonos(Engine):
    """Zonos3 Mini in Zyphra's package for Transformers."""

    key = "zonos"
    label = "Zonos3 Mini"
    repo = "Zyphra/ZONOS3-Mini-hf"
    # The package brings its own code, so only this reviewed version may run.
    revision = "e39d30df560125d9c434acd5cb0e83e4c2d64e0d"
    size = "2.4 GB"
    CODES = {"en": "en_us", "fr": "fr_fr", "pt": "pt_br", "zh": "cmn", "nb": "no"}
    languages = frozenset(
        "en fr es de it pt nl pl ru sv tr uk cs da fi el hu no nb ro sk bg zh ja ko ar "
        "he vi id th tl ms ka hi bn ta te mr gu kn ml pa or ur".split()
    )
    # The other languages reach the model as written, with digits left as they are.
    NORMALIZED = frozenset("en zh ja ko de es fr it pt".split())

    def installed(self) -> bool:
        """Tell whether a recent enough Transformers is present."""
        try:
            version = importlib.metadata.version("transformers")
        except importlib.metadata.PackageNotFoundError:
            return False
        numbers = [int(n) for n in re.findall(r"\d+", version)[:2]]
        return numbers >= [4, 57] and find_spec("torch") is not None

    def built_in(self) -> dict[str, dict[str, str]]:
        """Return the voices that come with the model."""
        table = Path(__file__).parent / "reader_assets" / "zonos.json"
        return json.loads(table.read_text(encoding="utf-8"))

    @functools.cached_property
    def model(self) -> Any:
        """Load the model, on the graphics card if there is one."""
        path = self.model_folder()
        import torch
        from transformers import AutoModel

        # Half precision needs 2.8 GB instead of 4.7 GB on a graphics card, but
        # most processors only emulate it.
        fast = torch.cuda.is_available()
        dtype = torch.bfloat16 if fast else torch.float32
        model = AutoModel.from_pretrained(path, trust_remote_code=True, dtype=dtype)
        return model.to("cuda" if fast else "cpu").eval()

    def speaker(self, voice: str, lang: str) -> dict[str, Any]:
        """Return the arguments that select a voice.

        A voice copied from a recording in another language often turns the text
        into gibberish. Such voices only lend their character.
        """
        if voice.startswith(SAVED):
            from src.reference import VoiceReference

            clip, transcript = saved_clip(voice[1:])
            audio, rate = VoiceReference.from_path(clip, transcript).decode()
            speaker = {"speaker_audio": audio, "speaker_sample_rate": rate}
            if language(clip) == lang:
                # The model copies the sound of a voice but not its pace, which it
                # takes in bytes of text per second.
                pace = len(transcript.encode()) * rate / len(audio)
                speaker["condition_values"] = {"speaking_rate": pace}
            return speaker
        native = self.built_in()[voice]["lang"] == lang
        return {"voice": voice, "speaker_mode": "reference" if native else "embedding"}

    def speak(
        self, text: str, voice: str, lang: str, quick: bool, gone: Gone
    ) -> tuple[np.ndarray, int]:
        """Return the samples and sampling rate of a spoken passage.

        Now and then the model skips text or does not find the end. A take of
        an unlikely length is spoken again, and the more likely one is kept.
        """
        model = self.model
        speaker = self.speaker(voice, lang)
        if lang not in self.NORMALIZED or not find_spec("zyphra_textnorm"):
            text = spell_numbers(text, lang)
        usual = max(1.0, spoken_length(text))
        takes = []
        hook = watch(model.lm, gone)
        try:
            for seed in (1, 2):
                take = model.generate(
                    text,
                    language=self.CODES.get(lang, lang),
                    seed=seed,
                    max_new_frames=int(15 * (2.5 * usual + 2)),
                    **speaker,
                )
                audio = take.waveform.numpy()
                ratio = max(len(audio) / take.sampling_rate, 0.01) / usual
                takes.append((max(ratio, 1 / ratio), seed, audio))
                if 0.5 < ratio < 2:
                    break
        finally:
            hook.remove()
        return min(takes)[2], take.sampling_rate

    def release(self) -> None:
        """Unload the model."""
        self.__dict__.pop("model", None)


ENGINES: dict[str, Engine] = {engine.key: engine for engine in (OmniVoice(), Zonos())}
