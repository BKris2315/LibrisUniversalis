"""Build a signed development APK with JDK 17 and Android SDK 35."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from libris.reader import publish


def run(*args):
    subprocess.run([str(x) for x in args], check=True)


def build():
    sdk = Path(
        os.environ.get("ANDROID_HOME")
        or os.environ.get("ANDROID_SDK_ROOT")
        or Path.home() / "Android/Sdk"
    )
    tools = sdk / "build-tools/35.0.0"
    android = sdk / "platforms/android-35/android.jar"
    dest = ROOT / "dist"
    dest.mkdir(exist_ok=True)
    apk = dest / "LibrisReader.apk"
    key = ROOT / "build/reader-debug.jks"
    key.parent.mkdir(exist_ok=True)
    if not key.exists():
        run(
            "keytool",
            "-genkeypair",
            "-keystore",
            key,
            "-storepass",
            "android",
            "-keypass",
            "android",
            "-alias",
            "reader",
            "-keyalg",
            "RSA",
            "-keysize",
            "2048",
            "-validity",
            "10000",
            "-dname",
            "CN=Libris Local Development",
        )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        assets = folder / "assets"
        assets.mkdir()
        index = publish(folder / "empty")
        shutil.copyfile(index, assets / "index.html")
        shutil.copyfile(index, dest / "LibrisReader.html")
        classes = folder / "classes"
        classes.mkdir()
        run(
            "javac",
            "--release",
            "8",
            "-classpath",
            android,
            "-d",
            classes,
            HERE / "ReaderActivity.java",
        )
        run(
            tools / "d8",
            "--min-api",
            "26",
            "--lib",
            android,
            "--output",
            folder,
            *classes.rglob("*.class"),
        )
        unsigned = folder / "unsigned.apk"
        run(
            tools / "aapt",
            "package",
            "-f",
            "-M",
            HERE / "AndroidManifest.xml",
            "-S",
            HERE / "res",
            "-A",
            assets,
            "-I",
            android,
            "-F",
            unsigned,
        )
        with ZipFile(unsigned, "a") as archive:
            archive.write(folder / "classes.dex", "classes.dex")
        aligned = folder / "aligned.apk"
        run(tools / "zipalign", "-f", "4", unsigned, aligned)
        run(
            tools / "apksigner",
            "sign",
            "--ks",
            key,
            "--ks-pass",
            "pass:android",
            "--out",
            apk,
            aligned,
        )
        run(tools / "apksigner", "verify", "--verbose", apk)
        print(apk)


if __name__ == "__main__":
    build()
