"""Create a desktop kit containing only the reader and launchers."""

import shutil
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from libris.reader import publish


def build():
    dest = ROOT / "dist"
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        shutil.copyfile(publish(Path(temp)), dest / "LibrisReader.html")
    with ZipFile(dest / "LibrisReader-desktop.zip", "w", ZIP_DEFLATED) as out:
        for name in ("LibrisReader", "LibrisReader.cmd"):
            shutil.copyfile(HERE / name, dest / name)
            if name == "LibrisReader":
                (dest / name).chmod(0o755)
            out.write(dest / name, name)
        out.write(dest / "LibrisReader.html", "LibrisReader.html")


if __name__ == "__main__":
    build()
