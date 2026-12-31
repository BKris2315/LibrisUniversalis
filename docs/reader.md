# Read and listen in Libris

**READ FILE** imports a book and opens a local page in the default browser. Choose source and target languages in the desktop app first. Libris bilingual HTML already carries both languages. **LIBRARY** reopens the shelf. The page works without a web server.

Use **Stacked** for pairs, **Side by side** for longer paragraphs on wide screens, or show one language. Tap a word to look it up, then choose **Save word**. **Words** opens your list. A selection marks the last reading row. Browser storage remembers that row, chapter, chapter audio position, saved vocabulary, theme and font size when available. Moving the page, changing browsers or clearing site data may reset them.

## Try a novel without running a model

From the repository root with Libris installed, run the following commands. Omit `--audio` to skip downloading recordings.

```sh
python -m tools.jekyll --audio
python -m libris read
```

This imports ten chapters of Robert Louis Stevenson's *Strange Case of Dr Jekyll and Mr Hyde*. The [English original](https://www.gutenberg.org/ebooks/43) and [Emilio Augusto Soulère's Spanish translation](https://www.gutenberg.org/ebooks/62627) have different paragraph breaks. The importer groups adjacent paragraphs by relative length within each chapter. Matches are approximate. Every paragraph stays in order.

Choose **EN · Chapter audio** for [Kristin Hughes](https://librivox.org/the-strange-case-of-dr-jekyll-and-mr-hyde-by-robert-louis-stevenson-2/) or **ES · Chapter audio** for [Mongope](https://librivox.org/el-extrano-caso-del-doctor-jekyll-y-el-senor-hyde-by-robert-louis-stevenson/). These LibriVox recordings include spoken introductions. The chapter controls select the corresponding recording. For highlighting during human narration, import a timed EPUB.

The demo downloads material to `build/reader-data`. Keep that directory for playback or specify a permanent location with `--cache PATH`. Links to recordings are absolute. Rerunning the command reuses cached files. The repository excludes these downloads. See each source for its credits and terms, including the COPYING files inside the FreeDict archives.

## Add books and dictionaries

```sh
libris read examples/story.en-es.bilingual.html
libris read novel.epub --source en --target es
libris read --source es --target en --freedict spa-eng.src.tar.xz
libris read --source en --target es --freedict eng-spa.src.tar.xz
```

Use the actual file names of the source archives from [FreeDict](https://freedict.org/downloads/). The importer reads TEI headwords and translation quotes. Install both directions for better coverage. The demo installs English and Spanish in both directions. Missing entries may show **Reverse matches** from the other dictionary. Results include multiple senses. Inflections, compounds, languages without word spaces and context-dependent meanings remain challenging. Tapping words never calls a translation service.

Normal input formats use the translator's text extraction. For sentence pairs, open a Libris bilingual HTML export. Other bilingual export formats currently import as plain reading text. Add `--model opus` to translate a single-language book directly into reader pairs. This uses the existing model backend and may download weights. Large jobs can take time and this reader command has no resume cache.

## How Storyteller fits

[Storyteller's alignment guide](https://storyteller.sh/docs/the-algorithm/) explains how it connects an EPUB to a matching audiobook. Whisper produces a timed transcript. Storyteller finds likely chapter starts using approximate text matches and searches a moving window for individual sentences. It estimates times for gaps. An abridgment, different translation or skipped foreword can make matches drift.

The portable result is an EPUB with [media overlays](https://www.w3.org/TR/epub-33/#sec-media-overlays). A SMIL file connects each text fragment ID with an audio file and start and end times. For example, a sentence can point to seconds 12.4 through 17.8 of a recording. Libris follows the EPUB spine, resolves these links, stores the referenced audio locally and highlights the current fragment during playback.

1. In Storyteller, pair the original EPUB and a recording in that language, run alignment and download the resulting read-aloud EPUB.
2. Open that file with **READ FILE** or use the commands below. The second command translates each narrated fragment while retaining its timing.
3. Choose **Synced audio** and press play. Select a row to seek. A word tap pauses playback for lookup.

```sh
libris read guided.epub --target es
libris read guided.epub --target es --model opus --device cpu
```

Libris reads the embedded timings locally. It does not run Whisper or require a Storyteller account. The guided import is a transcript view of narrated fragments only. It expects XHTML IDs, local audio, explicit clip ends and a browser-compatible codec. Untimed material, images and original page layout are omitted. Test with your edition before relying on it. The importer was checked with a constructed EPUB fixture. A real Storyteller export still needs validation.

The timings belong to the spoken language. To synchronize a Spanish recording independently, align it with the Spanish edition in Storyteller. A future step is to associate both sets of timings with the same paragraph pairs so switching languages can preserve the passage.

## Book2Speech and system voices

```sh
libris read novel.en-es.bilingual.html --manifest audio/manifest.json --narration en
```

Use a Book2Speech manifest with one local audio file per reader chapter in matching order. The language and chapter count must agree. Keep the recordings under the manifest directory. This imports chapter playback. Subtitle timings are currently unused. For **Local voice**, Libris uses an installed voice exposed as local by the browser. Availability and voice quality vary. The reader does not install a TTS engine.

## Local files

The default shelf is `~/.libris/reader` in your user directory. Use `--library PATH` for another shelf and `--no-open` to build it without launching a browser. The generated index and JSON contain the complete imported texts and dictionaries in plaintext. Keep them private. Reimporting the same text refreshes its entry. The browser loads the whole shelf into memory, so separate shelves are useful for large collections.
