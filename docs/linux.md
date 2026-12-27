# Linux desktop

## Run the local build

From the repository folder on the Linux computer where you built the app, run

```bash
./dist/LibrisUniversalis/LibrisUniversalis
```

You can also open the executable from your file manager. Keep the adjacent `_internal` directory with it. The build directory is local and excluded from Git. For a fresh clone, use the [installation guide](guide.md#install) and run `libris gui`, or build the executable below.

Select **LIGHT** or **DARK** at the top right. Your choice is saved on this computer. Select an output format by pressing one of the eight format keys. To swap the original and translation languages, use the button between the language selectors.

| Dark | Light |
| --- | --- |
| [![Dark interface](images/desktop-dark.png)](images/desktop-dark.png) | [![Light interface](images/desktop-light.png)](images/desktop-light.png) |

The same executable accepts [terminal commands](guide.md#terminal-reference).

```bash
./dist/LibrisUniversalis/LibrisUniversalis list
./dist/LibrisUniversalis/LibrisUniversalis translate examples/story.txt --source en --target es --device cpu --format html --output editions
```

Weights download separately. Install Calibre for PDF, AZW3 and MOBI output and for Kindle input. Install LibreOffice for legacy DOC input. The [model guide](models.md) covers offline use and optional servers.

## Build from source

Use a clean Python virtual environment and a C compiler (`cc`) on the Linux system where you intend to run the executable. For a CPU build on x86-64, run these commands from the repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install ".[gui,models]"
sh packaging/linux/build.sh
```

The build script compiles a small launcher and copies the interpreter and environment into `_internal`. Move the previous build aside before rebuilding. It can take several minutes and requires several gigabytes of free space. Linux distributions differ in their system libraries. Rebuild on the target distribution if the desktop loader reports incompatible libraries.
