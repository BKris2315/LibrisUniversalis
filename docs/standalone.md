# Libris Reader

The standalone reader opens a file list. Search by title, author or file name, sort by name or last opened, or filter for bilingual books, books with audio and started books. Select a title to read. **Files** returns to the list. There are no accounts or background sync services.

![Desktop file list](images/reader-files.png)

[Phone-width preview in Chrome](images/reader-phone.png)

Select **Settings** for [themes and keyboard shortcuts](reader.md#settings-and-shortcuts). Portable settings stay on the device. In a bilingual book, **Listen in** controls narration independently of the text layout.

## Linux and Windows

With Libris installed, run `libris-reader` or `python -m libris library`. This opens the desktop shelf in a separate Chrome, Edge or Chromium app window if one is available. The fallback opens the default browser. In a Linux bundle, use `./dist/LibrisReader` or `./dist/LibrisUniversalis/LibrisUniversalis library`.

[Live narration](reader.md#listen-as-you-read) uses a desktop Book2Speech installation. The standalone HTML and Android versions can play exported recordings with word timings without this service.

To use the standalone edition without Python, open `LibrisReader.html` in a recent browser. The desktop kit includes `LibrisReader.cmd` for Windows and `LibrisReader` for Linux. Keep these launchers alongside the HTML file. They prefer the installed Libris program when available.

**Add files** imports one or several unencrypted EPUBs, UTF-8 text files, Libris bilingual HTML editions or Libris ZIP exports. Expand **Import options** to set language codes for plain text and dictionary lookup. EPUB imports follow spine order and read text blocks. Complex layouts, illustrations, DRM and fixed-layout or scanned books are outside this importer. EPUB sections can differ from chapter headings. Use the [desktop library](reader.md) for additional formats and narrated EPUBs, then export a ZIP.

## Android

Install the development APK on a test device with Android 8 or newer and a current Android System WebView. The app opens its own local shelf and uses the Android document picker. Select **Add files** and choose a supported book or a Libris ZIP. Keep the ZIP intact. The app has no Internet permission. On-device voices depend on WebView support. Recorded audio travels with the ZIP.

The development build uses a local test signing key. Keep the key for subsequent installs of your own builds. A build signed with a different key may require uninstalling the old app and losing local app data. This APK has been built and signature-checked. Android device testing is still pending.

## Move a shelf

In the desktop translator, choose **Library → My books → Copy all to another device** and a new ZIP filename. Copy it to the other device, then select **Add files** there. The archive contains all books in the desktop translator's shelf, dictionaries, thesauri and referenced audio. Keep it private. The terminal equivalent is

```sh
python -m libris pack MyLibrary.zip
python -m libris pack TextOnly.zip --no-audio
```

A plain `library.json` import can carry text and word lists without audio. Use a standard ZIP under 4 GiB. Keep large audio collections in separate desktop shelves with the CLI's `--library` option. The importer limits decompressed text to 80 MB.

Each device stores its own reading progress, saved words and preferences. The last selected row and chapter are remembered. Progress is an estimate based on that selection. Imported books are copies in browser or Android app storage. They do not update the Python translator's shelf. The × button removes an imported copy after confirmation. Clearing browser or app data can remove all local imports. Keep your original files. Importing the same book again adds another copy.

## Build from a checkout

Install Libris first. To build just the desktop kit, run

```sh
python packaging/reader/build.py
```

For Android, use Linux with JDK 17 on PATH and Android SDK platform 35 plus build-tools 35.0.0. Set ANDROID_HOME if the SDK is outside ~/Android/Sdk. Run

```sh
python packaging/android/build.py
```

The build produces `dist/LibrisReader.apk` and verifies the signature. The development key lives in `build/reader-debug.jks`. Build output, private archives and signing keys are excluded from Git. Generated applications contain an empty shelf.
