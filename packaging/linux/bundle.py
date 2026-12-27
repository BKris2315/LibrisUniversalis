"""Bundle the active venv with a private copy of its Python interpreter."""

import shutil
import sys
import sysconfig
from pathlib import Path


def bundle(dest):
    if sys.prefix == sys.base_prefix:
        raise SystemExit(
            "Build in a clean virtual environment with the gui and models extras installed."
        )
    if dest.exists():
        raise SystemExit(f"Move {dest.parent} aside before rebuilding.")
    root = Path(__file__).resolve().parents[2]
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    lib = dest / "lib"
    stdlib = lib / version
    site = stdlib / "site-packages"
    (dest / "bin").mkdir(parents=True)
    shutil.copy2(sys.executable, dest / "bin" / "python")
    lib.mkdir()
    for library in Path(sysconfig.get_config_var("LIBDIR")).glob("libpython*.so*"):
        if (
            library.name.startswith("lib" + version + ".so")
            or library.name == "libpython3.so"
        ):
            shutil.copy2(library, lib)
    shutil.copytree(
        sysconfig.get_path("stdlib"),
        stdlib,
        ignore=shutil.ignore_patterns(
            "site-packages",
            "dist-packages",
            "__pycache__",
            "*.pyc",
            "test",
            "tests",
            "idlelib",
            "tkinter",
            "turtledemo",
            "ensurepip",
        ),
    )
    shutil.copytree(
        sysconfig.get_path("purelib"),
        site,
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            "PyInstaller",
            "_pyinstaller_hooks_contrib",
            "pyinstaller*.dist-info",
            "pip",
            "pip-*.dist-info",
            "libris",
        ),
    )
    shutil.copytree(
        root / "libris", site / "libris", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copy2(Path(__file__).with_name("desktop.py"), dest / "desktop.py")


if __name__ == "__main__":
    bundle(Path(sys.argv[1]))
