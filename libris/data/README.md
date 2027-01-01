# Word meanings

`meanings.jsonl.xz` lists the words of English, German, Spanish and Hungarian that share a meaning. Each line holds a description of the meaning and its words by language.

- **Source:** the English, German and Spanish editions of [Wiktionary](https://www.wiktionary.org/), written by their contributors and extracted by [Kaikki](https://kaikki.org/) with [Wiktextract](https://github.com/tatuylonen/wiktextract). Edition of 2026-10-30.
- **Changes:** reduced to the translations between these four languages. Remarks, unusable entries and words marked as archaic, rare, dialectal or offensive are left out.
- **License:** [Creative Commons Attribution-ShareAlike 4.0](https://creativecommons.org/licenses/by-sa/4.0/). It covers this file, not the code of Libris Universalis.

`python -m tools.meanings` builds the file again from the current editions. Change `TABLE` in `libris/meanings.py` afterwards, so that installed copies load the new table.
