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

For ordinary EPUBs, the reader loads XHTML in spine order, with Pandoc as a fallback. Text PDFs use Poppler’s `pdftotext` when available. Reading uses paragraphs. Libris splits them into sentences when you translate a book or match two editions. Narrated EPUBs keep their timed fragments.

**My books → Read** reuses the saved reader page while the shelf and reader files are unchanged. Long chapters load more rows as you scroll. Browser Find only searches the rows already loaded. Use the chapter menu to jump between sections.

## Make a bilingual book

Open **LIBRARY** and set your two languages at the top. **Primary** is the language you want to read. **Secondary** is the one you know, used for the translation and word meanings. **⇄** swaps the languages together with the editions you have chosen.

![New bilingual book with a Spanish and an English edition](images/library.png)

1. Open **New bilingual book**.
2. Choose the book in your primary language, your secondary language or both. Each side accepts a file (**Choose a file…**), a book from the shelf (**From my books**) or a search result (**Find online…**). Correct the title and author if the file name is unhelpful.
3. Select **Create book**. With two editions, Libris matches them. If you left one side empty, the model under **Translate with** translates the other one.

The new book appears under **My books**. The editions you started from are not changed.

### How two editions are matched

Libris compares sentences in the order they appear and then builds rows from the paragraphs of the primary edition. The editions may mark dialogue, break paragraphs or name chapters differently. Chapters that start together in both editions are kept together. A preface, glossary or chapter found in only one edition stays in the book as text without a counterpart. All text of both editions is kept.

**Compare meaning** uses a multilingual model on your CPU and gives the best matches. Two long novels of about 300,000 words each take roughly five minutes. The first use downloads about 122 MiB of [multilingual MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) files, and the option is on once they are installed. In a source installation, run `python -m pip install ".[pair]"` first. With the option off, Libris uses names, numbers and sentence lengths. This takes seconds, but more rows are slightly off.

To use only part of a book, select **Choose chapters…**, set where the story starts on each side and how many chapters to match.

Matching is approximate. Free translations, abridged editions and reordered scenes give weaker results, so check a few places before you export. Recordings of the primary edition stay attached. Those of the secondary edition stay attached where its chapters match.

### Find books online

**Find books** searches Project Gutenberg and Open Library in both languages at once. Enter a title or an author. Translated titles can differ completely, so the author often works better. Leave the field empty to browse Gutenberg.

- **Use as … edition** downloads a free Gutenberg EPUB and places it in **New bilingual book**.
- **Add to my books** downloads it to the shelf.
- **Open web page** is offered for Open Library results. Check the language and availability there. Borrowed books may only open in the provider's own reader.

Only the search words are sent. The Gutenberg catalogue is searched on your computer after its first download, and your book files are not uploaded.

### Export a bilingual book

1. Select a bilingual book under **My books**.
2. Choose **Export as file**, a file name and one of the eight formats: EPUB, HTML, TXT, DOCX, RTF, PDF, MOBI or AZW3. PDF, MOBI and AZW3 need Calibre.

Each primary passage sits directly above its match. A row can hold several paragraphs where the editions divide the text differently. Check the book in the reader first, because the file repeats any wrong match. The export contains text and chapter titles without illustrations or audio. An exported HTML file opens in Libris Reader as a bilingual book. Check your rights to both texts before sharing the file.

**Stop** interrupts the local worker handling a long import, download, match, translation or narration. Completed chapters may already be on the shelf. An external model server may continue processing a request after Libris disconnects.

### Listen as you read

Launch the desktop reader with [Book2Speech](https://github.com/BKris2315/book2speech) and at least one of the engines below installed in the same Python environment as each other. Put the Book2Speech command on PATH or select it under **Audio → Book2Speech** before using **Read**. For bilingual books choose the spoken language under **Listen in**. Select **Live voice**, choose a narrator and press **Play**. Use **Focus** to hide the contents. Change speed or pause from the playback bar.

| Engine | Languages | Runs on | Download |
| --- | --- | --- | --- |
| Kokoro | The eight below | Processor | About 330 MB |
| OmniVoice | Any, including Hungarian | NVIDIA graphics card with about 4 GB free | 3.3 GB |
| Zonos3 Mini | 43, including Hungarian | Graphics card with about 3 GB free, or processor | 2.4 GB |
| Higgs TTS 3 | 22, including Hungarian | NVIDIA graphics card with 6 GB, better 12 GB | 9.3 GB |

The narrator list shows only engines that are installed and speak the language. A model that is not on the computer yet is marked with its download size, and downloads when you first press **Play** with it.

**OmniVoice** designs a narrator the first time you use a voice in a language, and keeps it in `.libris/narrators` in your home folder so it stays the same person. Delete a file there to get a new narrator. It comes with the OmniVoice extra of Book2Speech.

**Zonos3 Mini** needs Transformers 4.57 or later, which the OmniVoice extra includes. It has 27 voices in ten languages. In other languages, such as Hungarian, they speak with a strong foreign accent. To avoid it, [design or copy a narrator](#make-your-own-narrator) in that language. On a processor it speaks about as fast as you listen, so expect short waits between passages. Install `zyphra-textnorm` for better reading of dates, currencies and units in English, German, Spanish, French, Italian, Portuguese, Chinese, Japanese and Korean. The model package runs Python code from its publisher, Zyphra. Libris loads one fixed version of it.

**Higgs TTS 3** follows the mood of the text most closely, because it understands instructions such as *sad* or *angry*. It needs Transformers 5.3 or later and torchaudio in the Book2Speech environment. On a card with less than 12 GB, Libris loads it in 8 bits. That fits into 5 GB. A single passage would take a GTX 1660 Ti four times as long as you need to listen to it, so Libris speaks up to ten at once, as many as fit into the graphics memory. Such a card then needs about 0.8 seconds for each second of speech. Close other programs that use the card.

In live reading with Higgs TTS 3, playback waits until Libris expects to go on without a gap, and shows how long that takes. On a GTX 1660 Ti this is about a minute and a half after the first **Play**, and less than a minute after a jump to another place. In an audiobook, the chunk number can stand still for some minutes and then jump, because the passages do not end in order. Record all chapters together if you can. The model is then loaded only once, and the next chapter begins while the last passages of the one before are still being spoken.

Without a narrator of yours, Higgs TTS 3 invents one and keeps it in `.libris/narrators`. See its [license terms](licensing.md) before you publish a recording.

Your own narrators appear in all three engines, marked **saved**. Those recorded in the language of the book come first.

Kokoro voices:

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

The reader remembers one voice per language. Kokoro reports word times for English only. In other languages Libris derives them from the length of each sound, so a highlight can be slightly off around numbers and contractions. Chinese and Japanese text is highlighted by phrase. The other engines report no word times. Libris derives them from the pauses in the speech and the length of the words, usually to within a fifth of a second.

Inspired by [OpenReader](https://github.com/richardr1126/openreader), playback starts after the first short passage, except with Higgs TTS 3, and keeps preparing speech while you listen. Up to ten passages, usually two to three minutes, wait ahead of the current one, and playback continues into the next chapter. If the computer generates speech more slowly than you listen, playback waits for the next passage and then resumes.

Passages end where sentences end, because a model reads each passage on its own and a cut inside a sentence sounds like a break. Libris also checks what OmniVoice, Zonos3 Mini and Higgs TTS 3 say. It shortens pauses that no punctuation mark explains and removes clicks before the first word. If there is time, a speech recognizer listens for syllables said twice and for missing words, and a passage with such flaws is spoken again. The recognizer runs on the processor and covers Arabic, Dutch, English, Finnish, French, German, Greek, Hungarian, Italian, Polish, Portuguese, Russian and Spanish. Each language is a download of 1.3 GB, which starts in the background the first time you listen to it with one of these engines.

Generated passages are stored in `.libris/speech` in your home folder and reused when you go back or reopen the book. The oldest are removed above 1 GB, which holds about four hours. The files contain narrated book text. You can delete the folder at any time. This cache is separate from saved audiobooks.

Models and Kokoro voices download on first use and stay in the Hugging Face cache. Allow time for the initial download, and 10 to 15 seconds for the other engines to start. They leave the memory after five minutes without new speech. The local worker stays available while the reader is open, even when paused, and expires about 15 minutes after the page closes. Returning to Library closes the embedded voice worker. Reopen the reader to start a new session.

Kokoro audio with word times can also be generated in advance in the same languages. For an existing recording, select its book, language and chapters under **Audio**, then choose **Word timing**. Source installs need `python -m pip install ".[align]"`. The first run fetches a Whisper model. Matching uses the transcript and chapter text. Word highlights may skip unmatched words. Browser voices depend on the browser reporting word boundaries. Untimed audio needs alignment for word tracking.

### Make your own narrator

Open **Library → Narrators**. OmniVoice designs voices, and OmniVoice, Zonos3 Mini and Higgs TTS 3 can read with them. They need the same installation as [live reading](#listen-as-you-read).

To design a voice:

1. Select **Design** and choose the language, voice, age, pitch and pace. For an old storyteller, try **Man**, **Elderly**, **Very deep** and **Slow**.
2. Select **Design three takes**. This takes about half a minute on a graphics card. The result differs each time, so repeat it until you like one.
3. Play the takes, leave the best one selected, enter a name and select **Save**.

To copy a voice:

1. Select **Copy a recording** and choose a WAV, FLAC or MP3 file with 1 to 20 seconds of one clear voice. Use your own voice, or one whose owner has agreed.
2. Choose its language and write down exactly what is said.
3. Enter a name and select **Save**.

Under **Your narrators**, **Hear it read** lets any of the three engines read a sample. In the reader, choose the narrator under **Live voice**. Reopen the book if it was already open.

Zonos3 Mini takes the sound and accent of a voice from the recording. It also takes the pace, if the book is in the language of the recording. OmniVoice stays closer to the original. Designed voices come from OmniVoice, whose model is licensed for non-commercial use only.

#### Add moods

OmniVoice and Zonos3 Mini speak the way the recording sounds, so a calm recording gives a calm voice even in a fight. Give a narrator more recordings, and Libris picks the one that suits each passage:

1. Select **Copy a recording** and choose a recording of the same person who sounds cheerful, sad, tense or angry, or who reads a dialogue.
2. Set **Use for** to that mood, and write down exactly what is said.
3. Enter the name of the narrator you already have and select **Save**.

Passages without a suitable recording use the main one. Higgs TTS 3 needs no extra recordings, since it can act every mood with one voice.

A small language model chooses the moods on your computer. Install [Ollama](https://ollama.com/download) and run `ollama pull gemma3:4b` once (3.3 GB). To use another model, set the environment variable `LIBRIS_MOOD_MODEL` to its name. It runs on the processor and takes about five seconds for each passage. Without it, Libris only tells dialogue from narration. The same happens while you wait for the first passages.

Narrators are stored in the voice folder of Book2Speech, which shows them too: `~/.local/share/book2speech/voices` on Linux and `%APPDATA%\book2speech\voices` on Windows.

### Add audio to a book

Open **Audio**, or choose **Add audio** under **My books**. Select the book, the language to read in and the chapters.

- **Use a recording** searches [LibriVox](https://librivox.org/) by author or title. Recordings of the same text come first. **Download and add** shows the tracks next to the chapters. Set where the story starts on each side, since many recordings begin with an introduction. One track is needed for each chapter.
- **From files…** adds audio that Book2Speech has already generated. Choose its manifest.
- **Generate speech** reads the chapters with Kokoro, OmniVoice, Zonos3 Mini or Higgs TTS 3. Install [Book2Speech](https://github.com/BKris2315/book2speech) and the engine separately. Pick a voice from the list, enter an OmniVoice style or keep the default. For the last three, the list holds [your narrators](#make-your-own-narrator). Their recordings highlight the words as they are spoken. A long book takes hours and much disk space. Finished chapters are saved as it progresses.

To record a new bilingual book straight away, tick **Also record … audiobook afterwards** before you create it.

Downloads and generated narration are stored under the local shelf in `sources` and `narration`.

### Look up words

Tap a word in the reader to see its meaning. Click outside the box, press `Esc` or choose **Close** to return to the text. Libris looks for the base form too, so *houses* finds *house*, *began* finds *begin* and Hungarian *könyökét* finds *könyök*. The box names the base form if it differs. This covers English, Hungarian, Spanish, French, Italian, Portuguese and German. In other languages the word must appear in the dictionary as written.

Choose the language under **Meaning in** in the box. It does not have to be a language of the book. For example, you can read an English and Hungarian book and see Spanish meanings. The reader remembers your choice.

Manage dictionaries under **Library → Word meanings**:

- **Show meanings in** sets the language for all books. **The other language of the book** follows each book. The last choice counts, whether you make it here or in the reader.
- **Installed** lists your dictionaries. **Remove** deletes the selected one.
- **Add a dictionary** works for any two languages. **Download** builds both directions from everything Libris knows about the pair, as described below. Set **To** to **Synonyms** for the English [LibreOffice MyThes data](https://github.com/LibreOffice/dictionaries/tree/master/en).
- **Load file…** accepts FreeDict archives, MyThes `.dat` files and UTF-8 JSON files with word keys and string or list values, for example `{"door": ["puerta", "portal"]}`. A dictionary between two languages adds to what is known and works in both directions.

Libris keeps a database of word meanings. Each row is a meaning and holds its words in every language, so it works in any direction. It is filled from three sources:

- **Wiktionary** meanings for English, German, Spanish and Hungarian come with Libris and work offline.
- **[FreeDict](https://freedict.org/)** dictionaries are added when you download a pair it covers. For a pair it does not cover, Libris fetches its dictionaries to and from English for any language that the Wiktionary meanings lack.
- **Your files** are added when you load them.

If no source translates a word, Libris looks for a way through a third language, for example from Hungarian to English to Spanish. It marks these guesses with **≈**. Treat them with care, because the word in the middle can have several meanings. In a test, the first guess was wrong for about a quarter of the words from Hungarian to Spanish and almost half from Hungarian to German. Stated translations always come first.

The first download prepares the database, which takes about 15 seconds and 80 MB in the shelf folder. After that, a pair takes about half a minute. **Remove** takes a dictionary out of the reader but not out of the database.

Open the book again to see changes made in the library.

## Try a novel without running a model

From the repository root with Libris installed, run the following commands. Omit `--audio` to skip downloading recordings.

```sh
python -m tools.jekyll --audio
python -m libris read
```

This imports ten chapters of Robert Louis Stevenson's *Strange Case of Dr Jekyll and Mr Hyde*. The [English original](https://www.gutenberg.org/ebooks/43) and [Emilio Augusto Soulère's Spanish translation](https://www.gutenberg.org/ebooks/62627) have different paragraph breaks. The importer matches the sentences of each chapter in order. Matches are approximate.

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
