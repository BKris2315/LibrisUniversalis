# Libris Universalis

Translate a book locally and get two editions in one run. The first contains only the translation. The second keeps each source sentence directly above its translation, even when either sentence wraps.

> *Where is the library?*<br>
> ¿Dónde está la biblioteca?

Try the [sample input](examples/story.txt) or download and open the [Spanish](examples/story.es.html) and [bilingual](examples/story.en-es.bilingual.html) HTML files in a browser. These examples were generated on CPU with OPUS-MT.

## Install

Use 64-bit Python 3.11 in the repository directory. The first installation includes PyTorch and can take several gigabytes. For NVIDIA acceleration, install the appropriate [PyTorch build](https://pytorch.org/get-started/locally/) inside the virtual environment before installing the app.

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install ".[gui,models]"
libris gui
```

**Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ".[gui,models]"
libris gui
```

For terminal use alone, omit the `gui` extra. If using only Ollama or llama.cpp, omit `models`. The core package includes Pandoc. Legacy DOC needs [LibreOffice](https://www.libreoffice.org/) with `soffice` on PATH. MOBI and AZW3 need [Calibre](https://calibre-ebook.com/) with `ebook-convert` on PATH. On Windows the usual folders are `C:\Program Files\LibreOffice\program` and `C:\Program Files\Calibre2`.

## Translate

In the desktop app select a book, then choose the source language on the left and the target on the right. Pick a format and model and click **Translate book**. Leave **Weights** blank to download the matching Transformers model on first use.

The same job from a terminal looks like this.

```bash
libris list
libris translate examples/story.txt --source en --target es --model opus --device cpu --format epub --output editions
libris translate novel.epub --source en --target hu --model nllb-600m --format html --resume
libris translate --help
```

The first command that translates writes `editions/story.es.epub` and `editions/story.en-es.bilingual.epub`. By default, files go next to the input. Existing editions require explicit `--overwrite`. Stop with Cancel or Ctrl+C.

Use `--resume` from the first run for long books. It stores **plaintext** source and translated sentences in `.libris.sqlite` in the output folder. Repeat the command with the same model, languages and output directory to reuse completed sentences. Use a fresh directory after changing server weights or replacing a local model. Without this option, repeated sentences are cached in memory for one job.

## Choose a model

| Hardware starting point | CLI option | Setup |
| --- | --- | --- |
| CPU | `opus` | Small, pair-specific [OPUS-MT](https://huggingface.co/Helsinki-NLP/opus-mt-en-es). A direct model must exist under `Helsinki-NLP/opus-mt-SOURCE-TARGET`. |
| CPU or modest GPU | `nllb-600m`, `nllb-1.3b` | Multilingual [NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M), CC BY-NC 4.0, intended for research. |
| Larger GPU | `nllb-3.3b` | Same language mapping with larger weights. |
| Modest to high memory | `gemma-4b`, `gemma-12b`, `gemma-27b` | [TranslateGemma](https://ollama.com/library/translategemma) via Ollama. Model downloads are approximately 3.3, 8.1 and 17 GB respectively. Budget additional memory for inference. |
| Quantized CPU through high-end GPU | `hy-mt3` | [Tencent Hy-MT3](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF) via llama.cpp. Select 1.8B, 7B or 30B-A3B weights when starting the server. |

Check the individual model terms before use. The models have different licenses and language coverage. Test a representative chapter before choosing a model for an entire book.

**OPUS and NLLB** run in the app. `--device auto` uses CUDA when available and otherwise CPU. Force `cpu` or `cuda` as needed. For offline use, pass `--weights /path/to/model` pointing to a complete compatible Transformers model and tokenizer directory.

**TranslateGemma** requires [Ollama](https://ollama.com/). Start it locally, then run the following commands. Substitute the corresponding size in both commands to change variants.

```bash
ollama pull translategemma:4b
libris translate examples/story.txt --source en --target es --model gemma-4b --output gemma
```

**Hy-MT3** requires a [llama.cpp](https://github.com/ggml-org/llama.cpp) build supporting your chosen GGUF. Start the server with the downloaded file in one terminal, then run Libris in another.

```bash
llama-server -m path/to/model.gguf --alias hy-mt3 --host 127.0.0.1 --port 8080
libris translate examples/story.txt --source en --target es --model hy-mt3 --output tencent
```

For these server models, configure GPU offload and memory in the server. Libris sends each passage to the local chat endpoint on port 11434 or 8080. Use a trusted local server and local weights.

## Reading and export limits

- Inputs include UTF-8 TXT, DOC, DOCX (also accepted as .docs), RTF, EPUB, DRM-free AZW3/MOBI and text PDFs. Export cloud documents to DOCX first. Scanned pages require separate OCR. PDF reading order and Kindle title or navigation text may need cleanup.
- Outputs include EPUB, HTML, TXT, DOCX and RTF. HTML and EPUB request that readers keep pairs together. Page breaks depend on the reader. These are reflowed text editions. Images, original layout, chapter hierarchy and complex tables are not preserved.
- TXT uses one paragraph per line. Sentence splitting uses pySBD with English punctuation rules as a fallback. Very long units are subdivided for inference and rejoined. Each sentence is translated independently, so names, pronouns and literary style may need review.
- Run `python -m unittest discover -v` with the GUI extra installed. Tests use substitute model responses and require no weights.
