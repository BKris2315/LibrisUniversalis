"""Keep system converters on the original dynamic library path."""

import os
import sys


def main():
    saved = os.environ.pop("LIBRIS_SAVED_LD_PATH", "")
    if saved:
        os.environ["LD_LIBRARY_PATH"] = saved
    else:
        os.environ.pop("LD_LIBRARY_PATH", None)
    if len(sys.argv) > 1:
        from libris.__main__ import main as cli

        cli()
    else:
        from libris.gui import launch

        launch()


if __name__ == "__main__":
    main()
