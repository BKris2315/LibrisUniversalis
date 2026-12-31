# Read and listen in Libris

**READ FILE** imports a book and opens it inside the desktop window. Use **Library** or **Translator** in the top bar to switch views. Choose source and target languages in the desktop app first. Libris bilingual HTML already carries both languages. **LIBRARY** opens the catalogue and your shelf. The page works without a web server.

Use **Stacked** for pairs, **Side by side** for longer paragraphs on wide screens, or show one language. Tap a word to look it up, then choose **Save word**. **Words** opens your list. Drag across text to start narration at the beginning of that paragraph. Browser storage remembers that row, chapter, chapter audio position, saved vocabulary, theme and font size when available. Moving the page, changing browsers or clearing site data may reset them.

## Settings and shortcuts

**Settings** is available from Translator, Library and Reader. Select Parchment, Charcoal, Sage or Midnight. To change a shortcut, select its field and press the new combination. Clear the field to remove a shortcut. **Reset shortcuts** restores the defaults. Choose **Save settings** to apply your changes and return to the same page.

| Default keys | Action |
| --- | --- |
| `Ctrl+,` | Open settings |
| `Ctrl+1` / `Ctrl+2` | Translator / Library |
| `Ctrl+O` | Read a file |
| `Space` | Play or pause |
| `Alt+↑` / `Alt+↓` | Previous / next paragraph |
| `Alt+←` / `Alt+→` | Previous / next chapter |
| `Ctrl+=` / `Ctrl+-` | Increase / decrease text size |
| `F9` | Toggle focus mode |
| `Alt+W` | Saved words |

The standalone reader stores its own settings per browser or device. It omits the Translator shortcut. Some browsers reserve key combinations, so choose an alternative if the browser responds first.

## Choosing what to hear

In a bilingual book, choose one language under **Listen in**. This choice is saved for that book independently of the visible columns. For example, with English selected, highlighting a Spanish paragraph starts the matching English passage. If the next chapter has only a Spanish recording, the reader offers English speech where available and otherwise reports that narration is unavailable.

The bar above the playback controls shows the current passage and chapter, plus your position in the book as a percentage of all text rows. Drag the slider to move within a chapter. Use the arrows beside Play to move by paragraph. Recordings with word timings seek to the matching passage. For missing timings Libris estimates the position from the passage number and track duration. Use **Align recording** to improve that estimate.

[Phone-width playback preview](images/reader-playback-phone.png)

## Opening large books

For ordinary EPUBs, the reader loads XHTML in spine order, with Pandoc as a fallback. Text PDFs use Poppler’s `pdftotext` when available. Reading and pairing use paragraphs. Sentence splitting runs when you request translation. Narrated EPUBs keep their timed fragments.

**Library → Read** reuses the saved reader page while the shelf and reader files are unchanged. Long chapters load more rows as you scroll. Browser Find only searches the rows already loaded. Use the chapter menu to jump between sections.

## Find editions and recordings

Open **LIBRARY** in the desktop app. Set **Source** and **Target**. The language selectors control discovery, and **Active book** selects the edition that will receive audio or supply text. **Read** opens it in the same window.

![Libris Library with English and Spanish LibriVox results](images/library.png)

1. **Start from a file** with **Add local file**. Choose the file's language as Source before importing. Select **Gutenberg → Find for active book**. The app searches by title and uses author metadata when available. Edit the search if the filename is unhelpful.
2. **Or start from the catalogue**. Under **Gutenberg**, leave the search blank to browse books by language, or enter an author, title words or Gutenberg number. Use the arrows to page through 100 results at a time. **Refresh** fetches a new copy of the [Gutenberg catalogue](https://www.gutenberg.org/ebooks/offline_catalogs.html).
3. **Find related** uses the selected author to look for other editions in both languages and requests [LibriVox projects](https://librivox.org/api/info). It ranks Gutenberg books by shared subjects and title words. LibriVox lists exact Gutenberg source links first, followed by overlapping titles. Chapter count helps break ties. Other works by the author remain visible because translated titles can differ completely. Check the translator and narrator on **LibriVox page**. Results are suggestions and a search covers up to 500 LibriVox projects.
4. **Add edition** imports the selected EPUB into the shelf. To combine existing texts, import both editions, switch **Active book** to the first, then select the second under **Pair and create → Pair chapters**. Adjust both starts and the count. Only the displayed chapter pairs become part of the new bilingual book. Original editions stay on the shelf. Check **Compare meaning** to combine paragraph lengths with semantic similarity.
5. **LibriVox → Match and download** previews the track list for the selected recording. Set the book start, recording start and count. Verify the last match too. Confirm to download the selected MP3s from Internet Archive and attach them in order. Repeat for the other language. This requires one track per selected chapter. You can attach a smaller range, then repeat for another range. Tracks spanning several chapters require separate editing or alignment.

For the supplied *Jekyll and Hyde* demo, **Find for active book** should surface English LibriVox project 2454 and Spanish project 12772. The demo has ten chapters. English starts at track 1 and Spanish at track 2, after the introduction. For a fresh import of Gutenberg 43 and 62627, the story starts at book sections 3 and 4 respectively in the editions tested. Check the titles in the preview because editions change.

### Pair a published translation

1. In **Library → Add local file**, confirm the author and title. Enter the published title in the target language if known. With catalogue search enabled the app checks Gutenberg and LibriVox. Providing the alternate title also starts an edition search after those checks.
2. Open **Editions** to refine the search or repeat it for another language. Try just the author if the titles differ. **Find editions** searches the local Gutenberg catalogue and queries Open Library. Online searches share search terms and language with the providers. Book text stays local.
3. Choose **Download and pair** for a Gutenberg EPUB. **Open listing** opens a provider page. Check the language, edition and availability there. A loan may only work inside the provider's reader. Use **Pair local file** with an accessible unencrypted edition, including one obtained elsewhere.
4. Confirm both starting chapters and the count. If both editions have a recognized prologue, the preview starts there and stops before recognized end matter such as a glossary. Libris also looks for plain chapter headings where “Chapter” and the number appear as separate paragraphs. To retry an earlier import, use **Pair and create → Pair chapters** on the two single-language shelf entries. This leaves the original imports unchanged. Chapters with attached audio keep their existing boundaries. Check for additional introductions, volume breaks, omissions and appendices. Choose shorter ranges if chapter boundaries change.
5. For **Compare meaning**, install `python -m pip install ".[pair]"` in a source installation. The first run downloads about 122 MiB of [multilingual MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) files. The option defaults on when cached. The CPU model considers up to 128 tokens per paragraph. With this option off, pairing uses length alone.

With chapter matching, the matcher keeps paragraph order and can group up to three paragraphs on one side with one on the other. It preserves the wording on both sides. Pairing is approximate, particularly with abridged books or reordered scenes. The reader saves a new shelf entry for the selected range. **Pair and create → Translate book** remains available separately.

### Export a bilingual book

1. Select the paired or translated book under **Active book**. A new pairing is selected automatically.
2. Choose **Export book**, a file name and one of the eight formats: EPUB, HTML, TXT, DOCX, RTF, PDF, MOBI or AZW3. PDF, MOBI and AZW3 need Calibre.

Each original passage sits directly above its match. Paired editions match whole paragraphs, so a row can hold several paragraphs where the editions divide the text differently. Check the pairing in the reader first, because the file repeats any wrong match. The export contains text and chapter titles without illustrations or audio. An exported HTML file opens in Libris Reader as a bilingual book. Check your rights to both texts before sharing the file.

### Books with missing or unreliable headings

In the chapter preview, select **Match continuous text**. Libris suggests this when either edition has one section or the section counts differ by more than a factor of three. You can turn it on even if the chapter counts agree.

Libris reads the body paragraphs of both editions in order, ignoring the chapter labels. It compares overlapping stretches of text and saves numbered sections, so one large document can be matched against many small chapters. **Compare meaning** works in this mode too. Check the beginning, middle and end of the result. Added introductions, abridgements and reordered passages can throw off the matches. Existing chapter recordings stay on the original editions because the section boundaries have changed.

**Stop** interrupts the local worker handling a long import, download, match, translation or narration. Completed chapters may already be on the shelf. An external model server may continue processing a request after Libris disconnects.

### Listen as you read

Launch the desktop reader with [Book2Speech](https://github.com/BKris2315/book2speech) and Kokoro installed in the same Python environment as each other. Put the Book2Speech command on PATH or select it under **Pair and create → Browse** before using **Read**. For bilingual books choose the spoken language under **Listen in**. Select **Kokoro live**, choose a voice and press **Play**. Use **Focus** to hide the contents. Change speed or pause from the playback bar.

| Language | Voices | Extra packages in the Book2Speech environment |
| --- | --- | --- |
| English (US and UK) | 28 | None |
| Spanish | 3 | None |
| French | 1 | None |
| Hindi | 4 | None |
| Italian | 2 | None |
| Portuguese (Brazil) | 3 | None |
| Chinese (Mandarin) | 8 | `pip install "misaki[zh]"` |
| Japanese | 5 | `pip install "misaki[ja]"`, then `python -m unidic download` |

The reader remembers one voice per language. Kokoro reports word times for English only. In other languages Libris derives them from the length of each sound, so a highlight can be slightly off around numbers and contractions. Chinese and Japanese text is highlighted by phrase.

Inspired by [OpenReader](https://github.com/richardr1126/openreader), playback starts after the first short passage and keeps preparing speech while you listen. Up to ten passages, usually two to three minutes, wait ahead of the current one, and playback continues into the next chapter. If the computer generates speech more slowly than you listen, playback waits for the next passage and then resumes.

Generated passages are stored in `.libris/speech` in your home folder and reused when you go back or reopen the book. The oldest are removed above 1 GB, which holds about four hours. The files contain narrated book text. You can delete the folder at any time. This cache is separate from saved audiobooks.

The Kokoro model and each voice download on first use and stay in the Hugging Face cache. Allow time for the initial download and CPU startup. The local worker stays available while the reader is open, even when paused, and expires about 15 minutes after the page closes. Returning to Library closes the embedded voice worker. Reopen the reader to start a new session.

Kokoro audio with word times can also be generated in advance in the same languages. For an existing recording, select its language and chapter range under **Pair and create → Align recording**. Source installs need `python -m pip install ".[align]"`. The first run fetches a Whisper model. Matching uses the transcript and chapter text. Word highlights may skip unmatched words. Browser voices depend on the browser reporting word boundaries. Untimed audio needs alignment for word tracking.

### Fill missing text or narration

- **Translate book** uses the active single-language book, the destination in **Pair and create**, and the model settings from the main window. Either language can be the starting point. The result is a new bilingual shelf entry. Use **Export book** to save it as a file.
- **Generate audiobook** reads whichever language you select in the active book. Choose Kokoro or OmniVoice. Install [Book2Speech](https://github.com/BKris2315/book2speech) and the desired engine separately. Use **Browse** for its command-line executable if it is outside PATH. Pick a Kokoro voice from the list or enter an OmniVoice style, or leave the field blank for defaults. **Kokoro · word timing** adds word highlighting. Model downloads and language support depend on your installation.
- **Attach manifest** uses audio already generated by Book2Speech. Generation runs once per reader chapter and caches WAV files by text and voice settings. Long books require substantial time and disk space. Completed chapters are saved as generation progresses. Previous files remain on disk.

Catalogue searches send search terms to LibriVox. Gutenberg filtering runs locally after the first catalogue download. The app does not upload your book files to these catalogues. Downloads and generated narration are stored under the local shelf in `sources` and `narration`.

### Configure word lookup

Under **Word tools**, select a direction. **Download FreeDict** installs a dictionary for that pair if available. Reverse the direction to install the other one. **Download English thesaurus** installs the [LibreOffice English MyThes data](https://github.com/LibreOffice/dictionaries/tree/master/en). Use **Load thesaurus** for another language, selected as the first language in the direction. MyThes files use the `.dat` format.

Both **Load dictionary** and **Load thesaurus** accept UTF-8 JSON files with word keys and string or list values, for example `{"door": ["puerta", "portal"]}`. A newly installed list replaces the selected one after confirmation. Clear either list independently. Reopen **Read** to see changes. Tapping a word shows dictionary results and any available synonyms.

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
