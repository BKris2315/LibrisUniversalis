# Libris Universalis

Translate a book locally and get two editions in one run. The first contains only the translation. The bilingual edition keeps each source sentence directly above its translation. Both editions preserve paragraph breaks and chapter headings when the source provides them.

> *Where is the library?*<br>
> ¿Dónde está la biblioteca?

Try the [sample input](examples/story.txt) or download and open the [Spanish](examples/story.es.html) and [bilingual](examples/story.en-es.bilingual.html) HTML files in a browser. These examples were generated on CPU with OPUS-MT.

[Linux executable and theme previews](docs/linux.md) · [Dark](docs/images/desktop-dark.png) · [Light](docs/images/desktop-light.png)

## Read an existing translation

Open **Library → New bilingual book**. Choose the book in the language you want to read and in the language you know, each from a file, your shelf or an online search. Libris matches the two editions sentence by sentence, even if they break paragraphs or mark dialogue differently. If you have only one edition, a model translates it. Then [save the result as a bilingual EPUB, PDF or other file](docs/reader.md#export-a-bilingual-book).

The desktop reader can [narrate on demand](docs/reader.md#listen-as-you-read) using Book2Speech with Kokoro in eight languages, or with OmniVoice, Zonos3 Mini or Higgs TTS 3 in many more, including Hungarian. You can [design a narrator or copy a voice](docs/reader.md#make-your-own-narrator) for them. Choose **Listen in** to hear one language while reading both. Highlight a paragraph to start there, or drag the progress bar to move through a chapter. [Settings and keyboard shortcuts](docs/reader.md#settings-and-shortcuts) are available across the desktop app.

![Libris reading a bilingual chapter with English narration](docs/images/live-reader.png)

## Standalone reader

Run `libris-reader` or `python -m libris library` for a searchable file list. **Add files** imports books from the device. **Library → My books → Copy all to another device** in the desktop translator prepares a ZIP for another computer or the Android reader. See the [Linux, Windows and Android guide](docs/standalone.md) and [file list preview](docs/images/reader-files.png).

## Read and listen

Translator, Library and Reader share one desktop window. Select **READ FILE** to open a book or a Libris bilingual HTML edition. Open **LIBRARY** to make bilingual books, search Project Gutenberg and Open Library, add LibriVox recordings or generated narration, and install dictionaries. See the [library walkthrough](docs/reader.md#make-a-bilingual-book) and [preview](docs/images/library.png).

From a source checkout with Libris installed, try a complete English and Spanish novel with both human narrations. This downloads the texts, dictionaries and about 170 MiB of audio.

```sh
python -m tools.jekyll --audio
python -m libris read
```

## Quick start

Use Python 3.10 or newer in a virtual environment on Windows or Linux. See the [installation guide](docs/guide.md#install) for platform-specific commands and optional converters.

```sh
python -m pip install ".[gui,models]"
libris gui
```

For a shared Python installation, preview dependency changes with `python -m pip install --dry-run ".[gui,models]"`. The command above reuses compatible installed packages. To reproduce the direct dependency versions tested on Linux with Python 3.10.13, use `python -m pip install -r requirements.txt` in a dedicated environment. The [version pins](requirements.txt) include the desktop and local models.

To try the included sample in a terminal, run this from the repository folder. The first run downloads the English-to-Spanish OPUS model.

```sh
libris translate examples/story.txt --source en --target es --device cpu --output editions
```

Open `editions/story.es.epub` for Spanish alone or `editions/story.en-es.bilingual.epub` for both languages.

| Input | Output |
| --- | --- |
| TXT, DOC, DOCX, RTF, EPUB, MOBI, AZW3, text PDF | EPUB, HTML, TXT, DOCX, RTF, **PDF, MOBI, AZW3** |

For **PDF, MOBI and AZW3 output**, install [Calibre](https://calibre-ebook.com/) and make sure `ebook-convert` is on PATH. The same tool reads DRM-free Kindle books. Legacy DOC input requires LibreOffice. Scanned pages need OCR first.

Choose one of the eight **Output Format** keys in the desktop app or use `--format pdf`, `--format mobi` or `--format azw3` in the terminal. [See the layout guide](docs/guide.md#reading-layout) for paragraph rules, justified text and tips on exporting several formats from one translation.

If an edition already exists, the desktop app and interactive terminal list the affected files and ask before replacing them. Cancel keeps the files unchanged. For scripts, use `--overwrite` to explicitly allow replacement.

## Languages

All 22 languages below are available as **both source and target**. Choose two different languages. Use the same codes for `--source` and `--target`. Run `libris list` to see the languages and models in your installed version.

| Language | Code | Language | Code |
| --- | --- | --- | --- |
| Arabic | `ar` | Italian | `it` |
| Chinese | `zh` | Japanese | `ja` |
| Czech | `cs` | Korean | `ko` |
| Dutch | `nl` | Polish | `pl` |
| English | `en` | Portuguese | `pt` |
| Finnish | `fi` | Romanian | `ro` |
| French | `fr` | Russian | `ru` |
| German | `de` | Spanish | `es` |
| Greek | `el` | Swedish | `sv` |
| Hindi | `hi` | Turkish | `tr` |
| Hungarian | `hu` | Ukrainian | `uk` |

For example, `--source hu --target en` reads Hungarian and writes English. Reverse the codes to translate English into Hungarian. The selected model must support that direction. OPUS looks for a separate model per direction. NLLB uses Simplified Chinese for `zh` and Modern Standard Arabic for `ar`.

## Documentation

- [User guide](docs/guide.md) covers setup, the desktop app, terminal options, resuming a book and troubleshooting.
- [Model guide](docs/models.md) covers OPUS-MT, NLLB-200, TranslateGemma and Hy-MT3, including CPU, GPU and local server setup.
- [Licensing and book rights](docs/licensing.md) explains how to share the software and what to check before distributing a translation.

## Development

Install the GUI extra and run `python -m unittest discover -v` from the repository root. Tests use substitute model responses and require no downloaded weights. The Calibre integration test runs when `ebook-convert` is installed.

## License

Starting with version 0.2.0, the [Libris Universalis Noncommercial License](LICENSE) permits noncommercial use, modification and sharing under its terms. This is a source-available license. Earlier versions retain their original terms. Books, model weights and dependencies have separate licenses.

**Commercial use requires prior written consent from [BKris2315](https://github.com/BKris2315), the original repository creator.** See [how to request permission](docs/licensing.md#request-commercial-permission).
