"""OmniVoice, Zonos3 Mini and Higgs TTS 3 as narrators for live reading.

Like ``live.py`` this runs under the Book2Speech Python interpreter, which holds
the packages. They speak languages that Kokoro lacks, such as Hungarian.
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
from collections import deque
from collections.abc import Callable, Collection, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

    from .higgs import Line

if __package__:
    from . import moods, takes
    from .narrators import SAMPLES, language, recordings, write
    from .takes import spoken_length
else:
    import moods
    import takes
    from narrators import SAMPLES, language, recordings, write
    from takes import spoken_length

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


class Model:
    """A model from Hugging Face that is downloaded when it is first needed."""

    label: str
    repo: str
    revision: str | None = None
    size: str
    weights = "model.safetensors"
    # Files to download. None stands for all.
    files: list[str] | None = None

    def __init__(self) -> None:
        """Prepare a model without loading anything."""
        self.fetching: threading.Thread | None = None
        self.failure = ""

    def folder(self) -> str | None:
        """Find the downloaded model without using the network."""
        from huggingface_hub import snapshot_download

        # Book2Speech may keep its models in a folder of its own.
        places: list[str | None] = [None]
        source = find_spec("src")
        if source and source.origin:
            own = Path(source.origin).parents[1] / ".hf-cache" / "hub"
            places.append(str(own))
        # Without the patterns, the files that were left out count as missing.
        options = {"allow_patterns": self.files} if self.files else {}
        for place in places:
            try:
                path = snapshot_download(
                    self.repo,
                    revision=self.revision,
                    cache_dir=place,
                    local_files_only=True,
                    **options,
                )
            except Exception:  # Not in this cache.
                continue
            if (Path(path) / self.weights).exists():
                return path
        return None

    def check(self) -> None:
        """Raise an error if this computer cannot run the model."""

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
            options = {"allow_patterns": self.files} if self.files else {}
            snapshot_download(self.repo, revision=self.revision, **options)
            if not self.folder():
                raise RuntimeError("The model file is missing.")
        except Exception as exc:
            self.failure = (
                f"The {self.label} download stopped. Press Play to go on. {exc}"
            )

    def loaded(self) -> bool:
        """Tell whether the model is in memory."""
        return "model" in self.__dict__

    def release(self) -> None:
        """Unload the model."""
        self.__dict__.pop("model", None)


class Listener(Model):
    """Speech recognizers that write down what they hear, letter by letter.

    Whisper would leave out a syllable that is said twice. These models have no
    idea of the language and write it down. They run on the processor.
    """

    label = "speech checker"
    size = "1.3 GB"
    weights = "pytorch_model.bin"
    files = ["*.json", weights]
    NAMES = {
        "ar": "arabic",
        "de": "german",
        "el": "greek",
        "en": "english",
        "es": "spanish",
        "fi": "finnish",
        "fr": "french",
        "hu": "hungarian",
        "it": "italian",
        "nl": "dutch",
        "pl": "polish",
        "pt": "portuguese",
        "ru": "russian",
    }

    def __init__(self) -> None:
        """Prepare a listener without loading anything."""
        super().__init__()
        self.lang = ""

    def prepare(self, lang: str) -> bool:
        """Load the recognizer for a language. Return whether there is one.

        Raises:
            Downloading: Until the download is complete.
            RuntimeError: If the download failed.
        """
        if lang not in self.NAMES or not (
            find_spec("transformers") and find_spec("torchaudio")
        ):
            return False
        if self.lang != lang:
            if self.fetching and self.fetching.is_alive():
                raise Downloading(f"Downloading {self.label} · {self.size}, only once…")
            self.release()
            self.repo = f"jonatasgrosman/wav2vec2-large-xlsr-53-{self.NAMES[lang]}"
            path = self.model_folder()
            from transformers import Wav2Vec2CTCTokenizer, Wav2Vec2ForCTC

            self.model = (
                Wav2Vec2ForCTC.from_pretrained(path).eval(),
                Wav2Vec2CTCTokenizer.from_pretrained(path),
            )
            self.lang = lang
        return True

    def hear(self, samples: np.ndarray, rate: int, lang: str) -> str | None:
        """Return what is said, or None if nobody can tell at the moment.

        The first call starts the download and does not wait for it.
        """
        try:
            if not self.prepare(lang):
                return None
        except (Downloading, RuntimeError, OSError, ImportError):
            return None
        import torch
        from torchaudio.functional import resample

        audio = resample(torch.as_tensor(samples, dtype=torch.float32), rate, 16000)
        audio = (audio - audio.mean()) / (audio.std() + 1e-7)
        recognizer, tokenizer = self.model
        with torch.inference_mode():
            scores = recognizer(audio[None]).logits[0]
        return tokenizer.decode(scores.argmax(-1))

    def release(self) -> None:
        """Unload the recognizer."""
        super().release()
        self.lang = ""


LISTENER = Listener()


class Task:
    """A passage to speak together with others."""

    def __init__(self, text: str) -> None:
        """Prepare a passage that nobody is waiting for."""
        self.text = text
        self.words = ""  # The text as the model receives it.
        self.seed = 1
        self.mood: Future[str] | None = None
        self.line: Line | None = None  # Tells how much of the take has been said.
        # The best take so far with its rating, as from ``Engine.judge``.
        self.best: tuple[float, np.ndarray] | None = None

    def gone(self) -> bool:
        """Tell whether nobody needs the passage any more."""
        return False

    def quick(self) -> bool:
        """Tell whether a listener is waiting, as in ``Engine.speak``."""
        return False

    def spoken(self, final: bool) -> None:
        """Learn of a new take, in another thread. ``final`` if it is the last."""


class Engine(Model):
    """One speech model with its voices and time on the graphics card."""

    key: str
    # Whether the engine has ``together``, for several passages at once.
    several = False
    # Languages the engine speaks. None stands for any.
    languages: frozenset[str] | None = None
    # A passage is spoken again if the first take has flaws, and the better one
    # is kept.
    TAKES = 2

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

    def suits(self) -> bool:
        """Guess quickly whether this computer can run the engine."""
        return True

    def identity(self, voice: str, lang: str) -> str:
        """Return a text that changes whenever the voice would sound different."""
        if voice.startswith(SAVED):
            name = voice[1:]
            clips = [saved_clip(name)[0], *recordings(name).values()]
            return " ".join(str(clip.stat().st_mtime_ns) for clip in clips)
        return self.revision or ""

    def moods(self, voice: str) -> Collection[str]:
        """Return the moods that a voice can speak in, besides calm."""
        return recordings(voice[1:]) if voice.startswith(SAVED) else ()

    def clip(self, voice: str, mood: str) -> tuple[Path, str]:
        """Return the recording and transcript of a saved narrator in a mood."""
        clip = recordings(voice[1:]).get(mood)
        if clip:
            return clip, clip.with_suffix(".txt").read_text(encoding="utf-8")
        return saved_clip(voice[1:])

    def written(self, text: str, lang: str) -> str:
        """Return the text as the model should receive it."""
        return spell_numbers(text, lang)

    def take(
        self,
        text: str,
        voice: str,
        lang: str,
        quick: bool,
        gone: Gone,
        mood: str,
        seed: int,
    ) -> tuple[np.ndarray, int]:
        """Return the samples and sampling rate of one attempt at a passage."""
        raise NotImplementedError

    def speak(
        self, text: str, voice: str, lang: str, quick: bool, gone: Gone
    ) -> tuple[np.ndarray, int]:
        """Return the samples and sampling rate of a spoken passage.

        Args:
            text: The passage.
            voice: A name from ``voices`` without the engine.
            lang: The language of the passage.
            quick: Whether a listener is waiting. There is no time for checks
                then, except for a take of an unlikely length.
            gone: Tells whether the listener has left.
        """
        mood = moods.choose(text, self.moods(voice), quick)
        text = self.written(text, lang)
        best: tuple[float, np.ndarray, int] | None = None
        for seed in range(1, self.TAKES + 1):
            samples, rate = self.take(text, voice, lang, quick, gone, mood, seed)
            score, samples = self.judge(text, samples, rate, lang, quick)
            if best is None or score < best[0]:
                best = score, samples, rate
            if score < takes.GOOD:
                break
        assert best is not None
        return best[1:]

    def judge(
        self, text: str, samples: np.ndarray, rate: int, lang: str, quick: bool
    ) -> tuple[float, np.ndarray]:
        """Rate a take as ``takes.flaws`` does, and mend it."""
        samples = takes.trim_start(samples, rate)
        gaps = takes.stray_pauses(text, samples, rate)
        seconds = len(samples) / rate
        if quick:
            score = takes.unlikely(text, seconds)
        else:
            silent = sum(end - start for start, end in gaps)
            heard = LISTENER.hear(samples, rate, lang)
            score = takes.flaws(text, seconds, silent, heard)
        return score, takes.mend(samples, rate, gaps)

    def read(
        self, texts: Sequence[str], voice: str, lang: str
    ) -> Iterator[tuple[np.ndarray, int]]:
        """Speak the passages of a book that nobody is waiting for, in order."""
        for text in texts:
            yield self.speak(text, voice, lang, False, lambda: False)


def watch(module: Any, gone: Gone) -> Any:
    """Stop a model between two steps once nobody waits for its result."""

    def step(*_: object) -> None:
        if gone():
            raise Cancelled

    return module.register_forward_pre_hook(step)


def spell_numbers(text: str, lang: str) -> str:
    """Write whole numbers as words, for models that were trained on words."""
    if lang == "hu":
        try:  # Book2Speech knows Hungarian endings, dates and ordinals.
            from src.hungarian import spoken_numbers

            text = spoken_numbers(text)
        except ImportError:
            pass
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
    def prompts(self) -> dict[tuple[str, ...], tuple[Any, takes.Pace]]:
        """Return the narrators in use by voice, language, mood and identity."""
        return {}

    def design(
        self, text: str, style: str, lang: str, speed: float = 1.0
    ) -> tuple[np.ndarray, int]:
        """Return a recording of a new person who matches a description."""
        samples = self.model.generate(
            text=text, instruct=style, language=lang, num_step=32, speed=speed
        )[0]
        return samples, self.model.sampling_rate

    def narrator(
        self, voice: str, lang: str, text: str, mood: str = moods.CALM
    ) -> tuple[Any, takes.Pace]:
        """Return the voice prompt and its pace. Design a new narrator if needed."""
        import torch
        from omnivoice.models.omnivoice import VoiceClonePrompt

        # A narrator that was recorded again or deleted has a new identity.
        key = (voice, lang, mood, self.identity(voice, lang))
        if key in self.prompts:
            return self.prompts[key]
        path = self.narrator_file(voice, lang)
        if voice.startswith(SAVED):
            from src.reference import VoiceReference

            clip, transcript = self.clip(voice, mood)
            audio, rate = VoiceReference.from_path(clip, transcript).decode()
        elif path.exists():
            prompt = VoiceClonePrompt.load(str(path))
            codec = self.model.audio_tokenizer
            with torch.inference_mode():
                codes = prompt.ref_audio_tokens.to(codec.device)
                audio = codec.decode(codes[None]).audio_values.flatten().cpu().numpy()
            pace = takes.pace(prompt.ref_text, audio, self.model.sampling_rate)
            self.prompts[key] = prompt, pace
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
            key = (voice, lang, mood, self.identity(voice, lang))
        self.prompts[key] = prompt, takes.pace(transcript, audio, rate)
        return self.prompts[key]

    def written(self, text: str, lang: str) -> str:
        """Return the text with numbers as words, unless the model reads digits."""
        return text if lang in ("en", "zh") else spell_numbers(text, lang)

    def take(
        self,
        text: str,
        voice: str,
        lang: str,
        quick: bool,
        gone: Gone,
        mood: str,
        seed: int,
    ) -> tuple[np.ndarray, int]:
        """Return the samples and sampling rate of one attempt at a passage."""
        model = self.model
        prompt, pace = self.narrator(voice, lang, text, mood)
        hook = watch(model, gone)
        try:
            audio = model.generate(
                text=text,
                voice_clone_prompt=prompt,
                language=lang,
                num_step=self.QUICK_STEPS if quick else self.STEPS,
                speed=pace.speed(text),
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

    def speaker(self, voice: str, lang: str, mood: str = moods.CALM) -> dict[str, Any]:
        """Return the arguments that select a voice.

        A voice copied from a recording in another language often turns the text
        into gibberish. Such voices only lend their character.
        """
        if voice.startswith(SAVED):
            from src.reference import VoiceReference

            clip, transcript = self.clip(voice, mood)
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

    def written(self, text: str, lang: str) -> str:
        """Return the text with numbers as words, unless the model does that."""
        if lang in self.NORMALIZED and find_spec("zyphra_textnorm"):
            return text
        return spell_numbers(text, lang)

    def take(
        self,
        text: str,
        voice: str,
        lang: str,
        quick: bool,
        gone: Gone,
        mood: str,
        seed: int,
    ) -> tuple[np.ndarray, int]:
        """Return the samples and sampling rate of one attempt at a passage.

        Now and then the model skips text or does not find the end.
        """
        usual = max(1.0, spoken_length(text))
        hook = watch(self.model.lm, gone)
        try:
            take = self.model.generate(
                text,
                language=self.CODES.get(lang, lang),
                seed=seed,
                max_new_frames=int(15 * (2.5 * usual + 2)),
                **self.speaker(voice, lang, mood),
            )
        finally:
            hook.remove()
        return take.waveform.numpy(), take.sampling_rate


class HiggsVoice(Engine):
    """Higgs TTS 3, which follows control tags for emotion and delivery."""

    key = "higgs"
    several = True
    label = "Higgs TTS 3"
    repo = "bosonai/higgs-tts-3-4b"
    revision = "239f63fb7b02b1aa085f98d9efae5e35cc5523e8"
    size = "9.3 GB"
    # The model knows about a hundred languages. These are the ones in Libris.
    languages = frozenset(
        "en es fr de hu it pt nl pl ru uk zh ja ko ar hi tr sv cs ro el fi".split()
    )
    # Gigabytes on the card that the model needs, and below which it is loaded in
    # 8 bits. Cards sold with 6 and 12 GB have a little more than these.
    LEAST, FULL = 5.5, 11.5
    TAGS = {
        "cheerful": "<|emotion:amusement|>",
        "sad": "<|emotion:sadness|>",
        "tense": "<|emotion:fear|>",
        "angry": "<|emotion:anger|>",
        "dialogue": "<|prosody:expressive_high|>",
    }

    def installed(self) -> bool:
        """Tell whether Transformers is recent enough to know the audio codes."""
        try:
            version = importlib.metadata.version("transformers")
        except importlib.metadata.PackageNotFoundError:
            return False
        numbers = [int(n) for n in re.findall(r"\d+", version)[:2]]
        return numbers >= [5, 3] and bool(
            find_spec("torch") and find_spec("torchaudio")
        )

    def built_in(self) -> dict[str, dict[str, str]]:
        """Return the voice that the model invents."""
        return {"narrator": {"label": "Invented narrator", "lang": ""}}

    def suits(self) -> bool:
        """Look for an NVIDIA driver, since loading PyTorch would take seconds."""
        return shutil.which("nvidia-smi") is not None

    def memory(self) -> float:
        """Return the gigabytes of memory on the graphics card."""
        import torch

        if not torch.cuda.is_available():
            return 0.0
        return torch.cuda.get_device_properties(0).total_memory / 1e9

    def check(self) -> None:
        """Require a graphics card that holds the model in 8 bits."""
        if self.memory() < self.LEAST:
            raise RuntimeError(
                "Higgs TTS 3 needs an NVIDIA graphics card with 6 GB, better 12 GB."
                " Choose another voice."
            )

    @functools.cached_property
    def model(self) -> Any:
        """Load the model, in 8 bits on a card with less than 12 GB."""
        self.check()
        path = self.model_folder()
        if __package__:
            from .higgs import Higgs
        else:
            from higgs import Higgs

        return Higgs(path, "cuda", small=self.memory() < self.FULL)

    @functools.cached_property
    def prompts(self) -> dict[tuple[str, ...], tuple[Any, str]]:
        """Return the narrators in use by voice, language, mood and identity."""
        return {}

    def moods(self, voice: str) -> Collection[str]:
        """Return the moods that a voice can speak in, besides calm."""
        return self.TAGS

    def narrator_file(self, lang: str) -> Path:
        """Return where the invented narrator is kept."""
        return NARRATORS / f"higgs-{lang}.wav"

    def identity(self, voice: str, lang: str) -> str:
        """Return a text that changes whenever the voice would sound different."""
        if voice.startswith(SAVED):
            return super().identity(voice, lang)
        path = self.narrator_file(lang)
        return str(path.stat().st_mtime_ns) if path.exists() else ""

    def narrator(self, voice: str, lang: str, text: str, mood: str) -> tuple[Any, str]:
        """Return the codes and words of a recording of the voice."""
        from src.reference import VoiceReference

        if voice.startswith(SAVED):
            clip, words = self.clip(voice, mood)
        else:
            clip, mood = self.narrator_file(lang), moods.CALM
            if not clip.exists():
                # Without a sample sentence the first words of the passage serve.
                words = SAMPLES.get(lang) or text[:140].rpartition(" ")[0] or text
                samples = self.model.generate(words, seconds=15)
                clip.parent.mkdir(parents=True, exist_ok=True)
                clip.with_suffix(".txt").write_text(words, encoding="utf-8")
                temp = clip.with_suffix(".tmp")
                write(temp, samples, 24000)
                temp.replace(clip)
            words = clip.with_suffix(".txt").read_text(encoding="utf-8")
        key = (voice, lang, mood, self.identity(voice, lang))
        if key not in self.prompts:
            audio, rate = VoiceReference.from_path(clip, words).decode()
            self.prompts[key] = self.model.encode(audio, rate), words
        return self.prompts[key]

    def take(
        self,
        text: str,
        voice: str,
        lang: str,
        quick: bool,
        gone: Gone,
        mood: str,
        seed: int,
    ) -> tuple[np.ndarray, int]:
        """Return the samples and sampling rate of one attempt at a passage."""
        line = self.line(text, voice, lang, mood)
        hook = watch(self.model, gone)
        try:
            samples = self.model.generate(**line, seed=seed)
        finally:
            hook.remove()
        return samples, 24000

    def line(self, text: str, voice: str, lang: str, mood: str) -> dict[str, Any]:
        """Return what the model needs to know to say a passage."""
        codes, words = self.narrator(voice, lang, text, mood)
        seconds = 2.5 * max(1.0, spoken_length(text)) + 2
        if tag := self.TAGS.get(mood):
            # A tag colors the sentence that it stands before.
            text = " ".join(tag + s.strip() for s in takes.sentences(text))
        return dict(text=text, recording=codes, words=words, seconds=seconds)

    def read(
        self, texts: Sequence[str], voice: str, lang: str
    ) -> Iterator[tuple[np.ndarray, int]]:
        """Speak the passages of a book, several at once, in order."""
        if not texts:
            return
        tasks = [Task(text) for text in texts]
        waiting, ready, told = iter(tasks), set(), 0
        longest = max((self.written(text, lang) for text in texts), key=len)
        for done in self.together(lambda: next(waiting, None), voice, lang, longest):
            ready.add(done)
            while told < len(tasks) and tasks[told] in ready:
                task = tasks[told]
                ready.remove(task)
                assert task.best is not None
                yield task.best[1], 24000
                task.best = None  # A book would fill the memory.
                told += 1

    def together(
        self,
        following: Callable[[], Task | None],
        voice: str,
        lang: str,
        longest: str,
        seconds: float = 0,
    ) -> Iterator[Task]:
        """Speak passages at once.

        The processor chooses the moods and checks the takes in the meantime, so
        the graphics card never waits. A take with flaws is repeated among the
        next passages.

        Args:
            following: Returns the next passage, or None if there is none for now.
            voice: A name from ``voices`` without the engine.
            lang: The language of the passages.
            longest: The longest text so far. It decides how many fit.
            seconds: How much speech to expect in a passage at least, if longer ones
                follow.

        Yields:
            Each passage after its last take, in no order.
        """
        if __package__:
            from .higgs import Line
        else:
            from higgs import Line

        model, tones = self.model, self.moods(voice)
        codes, said = self.narrator(voice, lang, longest, moods.CALM)
        # A token holds two letters or more, and a second has 25 frames.
        columns = len(codes) + (len(said) + len(longest)) // 2
        columns += int(30 * max(seconds, spoken_length(longest)))
        width = model.room(columns)
        waiting: deque[Task] = deque()
        speaking: dict[Line, Task] = {}
        checks: dict[Future[bool], Task] = {}
        finished: list[Task] = []
        director, critic = ThreadPoolExecutor(1), ThreadPoolExecutor(1)

        def look_ahead() -> None:
            # Moods are chosen only a little ahead. A whole book would keep the
            # processor from checking the takes.
            while len(waiting) <= width and (task := following()):
                task.mood = director.submit(
                    moods.choose, task.text, tones, task.quick()
                )
                waiting.append(task)

        def next_line() -> Line | None:
            settle()
            look_ahead()
            while waiting:
                task = waiting.popleft()
                if task.gone():
                    continue
                assert task.mood is not None
                task.words = self.written(task.text, lang)
                options = self.line(task.words, voice, lang, task.mood.result())
                task.line = Line(**options, seed=task.seed, gone=task.gone)
                speaking[task.line] = task
                return task.line
            return None

        def check(task: Task, codes: Any) -> bool:
            """Rate a take. Return whether it is the last one."""
            score, samples = self.judge(
                task.words, model.sound(codes), 24000, lang, task.quick()
            )
            if task.best is None or score < task.best[0]:
                task.best = score, samples
            final = score < takes.GOOD or task.seed == self.TAKES
            task.spoken(final)
            return final

        def settle() -> None:
            for done in [c for c in checks if c.done()]:
                task = checks.pop(done)
                if done.result():
                    finished.append(task)
                else:
                    task.seed += 1
                    waiting.appendleft(task)

        def results() -> Iterator[Task]:
            settle()
            while finished:
                yield finished.pop(0)

        try:
            while True:
                look_ahead()
                if waiting:
                    for line, codes in model.run(next_line, width, columns):
                        task = speaking.pop(line)
                        checks[critic.submit(check, task, codes)] = task
                        yield from results()
                elif checks:
                    wait(list(checks), return_when=FIRST_COMPLETED)
                else:
                    return
                yield from results()
        finally:
            for pool in (director, critic):
                pool.shutdown(wait=False, cancel_futures=True)

    def release(self) -> None:
        """Unload the model."""
        super().release()
        self.__dict__.pop("prompts", None)


ENGINES: dict[str, Engine] = {
    engine.key: engine for engine in (OmniVoice(), Zonos(), HiggsVoice())
}
