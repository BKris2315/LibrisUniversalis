# Licensing and book rights

[Home](../README.md) · [Full license](../LICENSE) · [Model guide](models.md)

## Using and sharing Libris Universalis

From version 0.2.0, the [Libris Universalis Noncommercial License](../LICENSE) permits free noncommercial use, study, modification and redistribution. Preserve the copyright notices and license, mark changes and dates, and keep the covered portions under the same terms when sharing. The full license governs.

| Activity | Creator’s commercial consent |
| --- | --- |
| Translating a public-domain novel for personal language practice | No |
| Sharing a free, noncommercial fork under the license | No |
| Translating a book for a paying client or for commercial publication | Required |
| Using the app internally to support commercial operations | Required |
| Selling a fork or running an ad-supported translation service | Required |

## Request commercial permission

Contact [BKris2315](https://github.com/BKris2315), the original creator of [Libris Universalis](https://github.com/BKris2315/LibrisUniversalis), through a contact method listed on the profile or a repository issue if available. Keep confidential details out of public issues.

Include your name or organization, the version or fork you plan to use, the commercial activity and whether you will distribute the software or offer a service. Ask for written approval identifying who may use it and for what purpose. Wait for explicit approval before starting and keep a copy. Silence or approval from a fork maintainer does not grant permission.

## Earlier versions and dependencies

Version 0.1.0 was released under [GPLv3](https://github.com/BKris2315/LibrisUniversalis/blob/be725c2/LICENSE). The new license does not revoke rights already granted under that version. The commercial restriction makes the current license source-available rather than [OSI open source](https://opensource.org/osd).

The GUI now loads [PySide6 Essentials](https://pypi.org/project/PySide6-Essentials/) separately under its LGPLv3 option. Third-party components remain under their own licenses. Review [Qt’s LGPL distribution requirements](https://www.qt.io/development/open-source-lgpl-obligations) before packaging Qt with the app, including notices, library source availability and the ability to replace the libraries.

The [word meanings](../libris/data/README.md) in `libris/data` come from Wiktionary under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). That license, not the noncommercial one, covers this file. Keep the credit when you share it, and share changed versions of it under the same terms.

Libris can download and run [Higgs TTS 3](https://huggingface.co/bosonai/higgs-tts-3-4b), which is not part of Libris. Built with Higgs TTS 3 licensed from Boson AI USA, Inc. Its [license](https://huggingface.co/bosonai/higgs-tts-3-4b/blob/main/LICENSE) allows research and noncommercial use. You may also publish audiobooks made with it, even for money, if you credit it visibly, for example: "This audio was created with Boson AI's Higgs Audio". Copy only voices whose owner has agreed.

## Translating a book

The app license does not automatically apply to translated text. Commercial use of the app to create that text still requires consent.

Before sharing a bilingual edition, check your rights to reproduce the original text as well as to translate it. Good starting points include your own writing, works in the public domain where you will use them, and material with explicit permission for translation and redistribution. Check the specific edition, including any modern translation or annotations.

Copyright exceptions depend on jurisdiction and circumstances. In the United States, the Copyright Office describes [translations as derivative works](https://www.copyright.gov/circs/circ14.pdf) and explains that [fair use is evaluated case by case](https://www.copyright.gov/fair-use/). An educational purpose alone does not establish permission to publish an entire book.

## Choosing weights

Check the model card and terms for the exact checkpoint. For example, [NLLB-200 distilled 600M](https://huggingface.co/facebook/nllb-200-distilled-600M) uses a noncommercial license. The creator’s permission cannot waive model restrictions. See the [model guide](models.md) for links to other providers.
