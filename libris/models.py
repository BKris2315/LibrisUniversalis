"""Model adapters. Heavy ML dependencies are loaded only for in-process inference."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

if TYPE_CHECKING:
    from .core import Job

LANGUAGES = {
    "en": ("English", "eng_Latn"),
    "es": ("Spanish", "spa_Latn"),
    "fr": ("French", "fra_Latn"),
    "de": ("German", "deu_Latn"),
    "hu": ("Hungarian", "hun_Latn"),
    "it": ("Italian", "ita_Latn"),
    "pt": ("Portuguese", "por_Latn"),
    "nl": ("Dutch", "nld_Latn"),
    "pl": ("Polish", "pol_Latn"),
    "ru": ("Russian", "rus_Cyrl"),
    "uk": ("Ukrainian", "ukr_Cyrl"),
    "zh": ("Chinese", "zho_Hans"),
    "ja": ("Japanese", "jpn_Jpan"),
    "ko": ("Korean", "kor_Hang"),
    "ar": ("Arabic", "arb_Arab"),
    "hi": ("Hindi", "hin_Deva"),
    "tr": ("Turkish", "tur_Latn"),
    "sv": ("Swedish", "swe_Latn"),
    "cs": ("Czech", "ces_Latn"),
    "ro": ("Romanian", "ron_Latn"),
    "el": ("Greek", "ell_Grek"),
    "fi": ("Finnish", "fin_Latn"),
}
MODELS = {
    "opus": "OPUS-MT · small CPU model",
    "nllb-600m": "NLLB · 600M distilled",
    "nllb-1.3b": "NLLB · 1.3B",
    "nllb-3.3b": "NLLB · 3.3B",
    **{f"gemma-{n}b": f"TranslateGemma · {n}B" for n in (4, 12, 27)},
    "hy-mt3": "Hy-MT3 · via llama-server",
}
DEVICES = ["auto", "cpu", "cuda"]


class TooLong(Exception):
    """Raised when a passage exceeds what the model can handle at once."""

    pass


def transformer(job: Job) -> Callable[[str], str]:
    """Load an OPUS or NLLB model and return its translate function.

    Raises:
        RuntimeError: If a dependency, the model or memory is missing.
        ValueError: If CUDA was requested but is unavailable.
    """
    try:
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
    except ImportError as error:
        raise RuntimeError(
            'Install model support with pip install ".[models]"'
        ) from error
    device = job.device
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError(
            "CUDA unavailable. Check PyTorch and your NVIDIA driver or use CPU."
        )
    opus = job.model == "opus"
    if opus:
        repo = f"Helsinki-NLP/opus-mt-{job.source}-{job.target}"
    else:
        size = job.model.split("-")[1].upper()
        repo = "facebook/nllb-200-" + ("distilled-" if size == "600M" else "") + size
    repo = job.weights or repo
    no_memory = (
        f"Not enough free GPU memory for {job.model}. Close other GPU apps, "
        "set the device to CPU or choose a smaller model. Ollama keeps a model "
        "loaded for a few minutes after use. Run 'ollama ps' to check and "
        "'ollama stop MODEL' to free it."
    )
    options = {} if opus else {"src_lang": LANGUAGES[job.source][1]}
    try:
        tokenizer = AutoTokenizer.from_pretrained(repo, **options)
        model = (
            AutoModelForSeq2SeqLM.from_pretrained(
                repo,
                dtype=torch.float16 if device == "cuda" else torch.float32,
            )
            .to(device)
            .eval()
        )
    except torch.cuda.OutOfMemoryError as error:
        raise RuntimeError(no_memory) from error
    except OSError as error:
        raise RuntimeError(
            f"Cannot load {repo}. Check model files and connection. "
            "OPUS pairs vary in availability. Try NLLB for other pairs. "
            f"{error}"
        ) from error
    generate = (
        {}
        if opus
        else {
            "forced_bos_token_id": tokenizer.convert_tokens_to_ids(
                LANGUAGES[job.target][1]
            )
        }
    )

    @torch.inference_mode()
    def translate(sentence: str) -> str:
        tokens = tokenizer(sentence, return_tensors="pt").to(device)
        if tokens.input_ids.shape[1] > 480:
            raise TooLong
        try:
            ids = model.generate(**tokens, **generate, num_beams=4, max_new_tokens=510)[
                0
            ]
        except torch.cuda.OutOfMemoryError as error:
            raise RuntimeError(no_memory) from error
        if len(ids) >= 511:
            raise TooLong
        return tokenizer.decode(ids, skip_special_tokens=True)

    return translate


def ollama_tag(model: str) -> str:
    """Return the Ollama name of a TranslateGemma model."""
    return "translategemma:" + model.split("-")[1]


def server(job: Job) -> Callable[[str], str]:
    """Return a translate function that uses a local model server."""
    hy = job.model == "hy-mt3"
    source, target = (LANGUAGES[x][0] for x in (job.source, job.target))
    port = 8080 if hy else 11434
    model = "hy-mt3" if hy else ollama_tag(job.model)
    service = "llama-server" if hy else "Ollama"
    url = f"http://127.0.0.1:{port}/v1/chat/completions"
    client = build_opener(ProxyHandler({}))

    def translate(sentence: str) -> str:
        if hy:
            prompt = f"Translate the following text into {target}. Output only the translation.\n\n{sentence}"
        else:
            prompt = (
                f"You are a professional {source} ({job.source}) to {target} ({job.target}) translator. "
                f"Preserve the meaning, tone and nuance. Produce only the {target} translation. "
                f"Please translate the following {source} text into {target}:\n\n{sentence}"
            )
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 2048,
            "stream": False,
        }
        try:
            request = Request(
                url, json.dumps(body).encode(), {"Content-Type": "application/json"}
            )
            with client.open(request, timeout=600) as response:
                choice = json.load(response)["choices"][0]
        except HTTPError as error:
            detail = error.read(1000).decode(errors="replace").strip()
            if not hy and error.code == 404 and "model" in detail.lower():
                raise RuntimeError(
                    f"Ollama is running, but {model} is unavailable. "
                    f"Download it once in a terminal, then retry.\n\nollama pull {model}"
                ) from error
            raise RuntimeError(
                f"{service} returned HTTP {error.code} for {model}. {detail or error.reason}"
            ) from error
        except (URLError, TimeoutError) as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, TimeoutError):
                raise RuntimeError(
                    f"{service} timed out while translating with {model}. "
                    "Check the server logs and available memory."
                ) from error
            hint = (
                "Start llama-server with Hy-MT3 on port 8080. "
                "Add -c 4096 -np 1 to limit its memory use."
                if hy
                else "Start the Ollama app or run 'ollama serve' in a terminal and keep it open. "
                "If Ollama is missing, install it from https://ollama.com/download."
            )
            raise RuntimeError(
                f"Cannot connect to {service} at 127.0.0.1:{port}.\n{hint}\n{reason}"
            ) from error
        if choice.get("finish_reason") == "length":
            raise TooLong
        return choice["message"]["content"]

    return translate


def external(model: str) -> bool:
    """Tell whether a model runs in a separate local server."""
    return model.startswith("gemma-") or model == "hy-mt3"


def translate_full(text: str, translate: Callable[[str], str]) -> str:
    """Translate text, splitting it where the model reaches its limit."""
    try:
        if len(text) > 1200:
            raise TooLong
        result = translate(text).strip()
        if not result:
            raise ValueError("Model returned an empty translation.")
        return result
    except TooLong:
        if len(text) < 8:
            raise ValueError(
                "Model exceeded its output limit on a short passage."
            ) from None
        middle = len(text) // 2
        spaces = [
            i
            for i, c in enumerate(text)
            if c.isspace() and len(text) // 4 <= i <= 3 * len(text) // 4
        ]
        cut = min(spaces, key=lambda i: abs(i - middle), default=middle)
        return " ".join(
            translate_full(part.strip(), translate) for part in (text[:cut], text[cut:])
        )
