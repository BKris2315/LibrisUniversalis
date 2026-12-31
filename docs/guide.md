# User guide

[Home](../README.md) · [Languages](../README.md#languages) · [Model setup](models.md) · [Licensing](licensing.md)

## Install

Upgrading an existing installation? Rerun the install command below to pick up the new DOCX writer and desktop bindings. The desktop interface uses PySide6 with Qt WebEngine for reading in the same window. See the [commercial use terms](licensing.md).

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

For terminal use alone, omit the `gui` extra. If using only Ollama or llama.cpp, omit `models`. The core package includes Pandoc. Legacy DOC needs [LibreOffice](https://www.libreoffice.org/) with `soffice` on PATH. MOBI and AZW3 input and PDF, MOBI and AZW3 output need [Calibre](https://calibre-ebook.com/) with `ebook-convert` on PATH. On Windows the usual folders are `C:\Program Files\LibreOffice\program` and `C:\Program Files\Calibre2`.

## Translate

In the desktop app select a book, then choose the source language on the left and the target on the right. Pick a model, select **Format** for both editions, then click **Translate book**. Leave **Weights** blank to download the matching Transformers model on first use.

The same job from a terminal looks like this.

```bash
libris list
libris translate examples/story.txt --source en --target es --model opus --device cpu --format epub --output editions
libris translate novel.epub --source en --target hu --model nllb-600m --format html --resume
libris translate --help
```

The sample translation writes `editions/story.es.epub` and `editions/story.en-es.bilingual.epub`. By default, files go next to the input. The app lists existing editions and asks before replacing them. Cancel keeps the files unchanged. Noninteractive commands require `--overwrite` to replace files. Stop with Cancel or Ctrl+C.

## Terminal reference

Run `libris translate PATH --source CODE --target CODE` with a file path and two different [language codes](../README.md#languages). Quote paths containing spaces.

| Option          | Default            | Effect                                                                                                  |
| --------------- | ------------------ | ------------------------------------------------------------------------------------------------------- |
| `--model`     | `opus`           | Select a [model variant](models.md).                                                                     |
| `--device`    | `auto`           | Use `cpu` or `cuda` to force a device for OPUS or NLLB. Leave on auto for server models.            |
| `--weights`   | Download on demand | Supply a local OPUS or NLLB model directory with tokenizer files.                                       |
| `--format`    | `epub`           | Choose `epub`, `html`, `txt`, `docx`, `rtf`, `pdf`, `mobi` or `azw3` for both editions. |
| `--output`    | Input directory    | Set a destination folder. Missing directories are created.                                              |
| `--resume`    | Off                | Save sentence pairs on disk and reuse matches.                                                          |
| `--overwrite` | Off                | Replace existing editions without asking.                                             |

The CLI sends progress to standard error and prints the two finished paths to standard output. Filenames depend on the input stem, languages and format. Use different folders to compare models.

## Resume and privacy

Use `--resume` from the first run for long books. It stores **plaintext** source and translated sentences in `.libris.sqlite` in the output folder. Repeat the command with the same model, languages and output directory to reuse completed sentences. Use a fresh directory after changing server weights or replacing a local model. Without this option, repeated sentences are cached in memory for one job.

In the GUI, check **Save plaintext pairs for resuming** before starting. Cancel stops the local translation worker. Previously committed sentence pairs remain available when resuming is enabled. The two finished books are written after translation completes. Changing the export format can reuse the same saved pairs.

Keep the output folder private for sensitive material. The cache can contain text from multiple books. After closing the app, you can remove `.libris.sqlite` if you no longer need to resume any of those jobs. This leaves exported editions intact.

## Reading layout

The translated edition joins sentences back into their source paragraphs. In the bilingual edition, each original sentence sits above its translation. A larger gap separates paragraphs. Rich formats request justified body text, so both edges of full lines align. Short final lines stay at their natural width. Readers may override fonts, spacing, alignment or page breaks.

- **EPUB and HTML** keep sentence pairs together where possible. HTML adjusts to the screen width. EPUB uses source headings for navigation. EPUB input also supplies the title and first creator when available.
- **PDF** uses A5 paper with page numbers. **MOBI and AZW3** are reflowable Kindle formats. These three exports use Calibre. Older MOBI readers may simplify the layout.
- **DOCX and RTF** are editable. DOCX keeps original rows with the following translation when possible. RTF uses line breaks within each paragraph.
- **TXT** has no font or alignment settings. A blank line marks a paragraph boundary. If the input contains no blank lines, each line starts a new paragraph.

For several formats, use the same output directory, model, weights and languages with `--resume` on every run. Each command creates both editions. The cache stores plaintext as explained [above](#resume-and-privacy).

```sh
libris translate examples/story.txt --source en --target es --output editions --resume --format pdf
libris translate examples/story.txt --source en --target es --output editions --resume --format mobi
libris translate examples/story.txt --source en --target es --output editions --resume --format azw3
```

## Input limits

- Inputs include UTF-8 TXT, DOC, DOCX (also accepted as .docs), RTF, EPUB, DRM-free AZW3/MOBI and text PDFs. Export cloud documents to DOCX first.
- Chapter heading levels come from structured formats such as EPUB and DOCX. The app reflows prose and omits images, original page layout and complex table formatting. For best results, use a source with explicit paragraph and heading styles.
- For faster PDF imports, install Poppler and put its `pdftotext` executable on PATH. On Debian or Ubuntu it is included in `poppler-utils`. Restart Libris after changing PATH. Libris falls back to pypdf if the command is missing, fails or returns no text.
- Scanned pages require separate OCR. PDF extraction depends on the text layer and may merge paragraphs or split them at page breaks. Kindle imports may include extra title or navigation text.
- Sentence splitting uses pySBD with English punctuation rules as a fallback. Very long units are subdivided for inference and rejoined. Each sentence is translated independently, so names, pronouns and literary style may need review.

## Troubleshooting

| Symptom                                                   | What to check                                                                                                       |
| --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `libris` command unavailable                            | Activate the environment used for installation. Try `python -m libris list`.                                      |
| OPUS fails to load                                        | Check the exact source-to-target pair, connection and disk space. See [model selection](models.md).                  |
| CUDA unavailable or out of memory                         | Retry with `--device cpu` or a smaller model. For server models change the server configuration.                  |
| DOC or Kindle import fails, or PDF or Kindle export fails | Run `soffice --version` or `ebook-convert --version` in the same terminal. Restart it after changing PATH.      |
| Empty or scrambled PDF text                               | Try selecting and copying text in a PDF reader. Run OCR or use an EPUB or TXT source if the reading order is wrong. |
| Local server connection fails                             | Check the [server port, loaded model and launch command](models.md).                                                 |
| Existing file error                                       | Choose another output folder or use `--overwrite` in a script to allow replacement.                       |
