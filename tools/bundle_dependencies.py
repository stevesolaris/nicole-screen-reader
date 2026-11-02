"""Gather everything the installed app needs into src-tauri/resources/.

Run from the repository root with the project venv before a release build:

    .venv\\Scripts\\python tools\\bundle_dependencies.py

It produces:
  resources/worker/     frozen Python worker (PyInstaller, no Python needed)
  resources/tesseract/  Tesseract OCR with English language data (Apache-2.0)
  resources/kokoro/     Kokoro-82M model and voices (Apache-2.0)
  resources/licenses/   licence texts for every redistributed component

GPL-licensed packages (phonemizer, espeak-ng) are deliberately left out so the
app can be distributed under its own terms. worker/espeak_cli.py uses a
user-installed eSpeak NG instead, if one is present.
"""
from __future__ import annotations

import argparse
import importlib.metadata as metadata
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESOURCES = ROOT / "src-tauri" / "resources"
BUILD = ROOT / "build" / "pyinstaller"
KOKORO_REPO = "hexgrad/Kokoro-82M"
DEFAULT_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR")

# Never shipped: copyleft licences that would bind the whole app.
GPL_EXCLUDES = ["phonemizer", "espeakng_loader", "misaki.espeak"]
# Large packages pulled in by imports the worker never exercises.
UNUSED_EXCLUDES = ["tkinter", "matplotlib", "IPython", "pytest", "scipy", "pandas", "cv2", "torchvision", "torchaudio"]
COLLECT_ALL = ["kokoro", "misaki", "en_core_web_sm", "spacy", "thinc", "language_tags", "uiautomation"]
COPY_METADATA = ["kokoro", "misaki", "spacy", "thinc", "en_core_web_sm", "torch", "transformers",
                 "huggingface_hub", "tokenizers", "safetensors", "tqdm", "regex", "numpy", "packaging",
                 "filelock", "pyyaml", "requests"]


def step(message: str):
    print(f"\n== {message}", flush=True)


def bundle_kokoro(out: Path):
    from huggingface_hub import snapshot_download

    step("Kokoro model and voices")
    source = Path(snapshot_download(KOKORO_REPO, allow_patterns=["config.json", "kokoro-v1_0.pth", "voices/*.pt"]))
    shutil.copytree(source, out, dirs_exist_ok=True)
    voices = sorted(p.stem for p in (out / "voices").glob("*.pt"))
    print(f"{len(voices)} voices: {', '.join(voices)}")


def bundle_tesseract(install: Path, out: Path, licenses: Path):
    step(f"Tesseract from {install}")
    exe = install / "tesseract.exe"
    if not exe.is_file():
        sys.exit(f"tesseract.exe not found in {install}; pass --tesseract <folder>")
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(exe, out)
    for dll in install.glob("*.dll"):
        shutil.copy2(dll, out)
    tessdata = out / "tessdata"
    tessdata.mkdir(exist_ok=True)
    for name in ("eng.traineddata", "osd.traineddata"):
        shutil.copy2(install / "tessdata" / name, tessdata)
    # pytesseract's image_to_data relies on the tsv config file.
    shutil.copytree(install / "tessdata" / "configs", tessdata / "configs", dirs_exist_ok=True)
    licence = install / "doc" / "LICENSE"
    if licence.is_file():
        shutil.copy2(licence, licenses / "tesseract-LICENSE.txt")


def freeze_worker(out: Path):
    step("Freezing the Python worker")
    dist = BUILD / "dist"
    command = [
        sys.executable, "-m", "PyInstaller", str(ROOT / "worker" / "reader_worker.py"),
        "--name", "reader_worker", "--onedir", "--console", "--noconfirm", "--clean",
        "--distpath", str(dist), "--workpath", str(BUILD / "work"), "--specpath", str(BUILD),
        "--paths", str(ROOT / "worker"), "--hidden-import", "espeak_cli",
        # Frozen apps ignore PYTHONUTF8; without this, OCR text with accents or
        # emoji fails to print through the cp1252 console encoding.
        "--python-option", "X utf8",
    ]
    for name in COLLECT_ALL:
        command += ["--collect-all", name]
    for name in COPY_METADATA:
        command += ["--copy-metadata", name]
    for name in GPL_EXCLUDES + UNUSED_EXCLUDES:
        command += ["--exclude-module", name]
    subprocess.run(command, check=True, cwd=ROOT)
    shutil.copytree(dist / "reader_worker", out, dirs_exist_ok=True)
    # --collect-all copies misaki's sources as data; its espeak binding is
    # replaced at runtime by worker/espeak_cli.py, so drop the unusable copy.
    (out / "_internal" / "misaki" / "espeak.py").unlink(missing_ok=True)
    leaked = [p for p in out.rglob("*")
              if p.name.lower().startswith(("espeak", "phonemizer", "libespeak")) or "espeak-ng-data" in p.parts]
    if leaked:
        sys.exit("GPL components leaked into the build:\n" + "\n".join(map(str, leaked)))


def collect_python_licenses(licenses: Path):
    step("Python package licences")
    lines = []
    for dist in sorted(metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = dist.metadata["Name"]
        if name.lower().replace("_", "-") in {"phonemizer-fork", "espeakng-loader", "pyinstaller",
                                              "pyinstaller-hooks-contrib", "pip", "setuptools"}:
            continue
        licence = dist.metadata.get("License-Expression") or (dist.metadata.get("License") or "").split("\n")[0]
        lines.append(f"{name} {dist.version}: {licence.strip() or 'see licence file'}")
        for file in dist.files or []:
            if any(key in file.name.upper() for key in ("LICENSE", "LICENCE", "COPYING", "NOTICE")):
                path = Path(file.locate())
                if path.is_file():
                    shutil.copy2(path, licenses / f"{name}-{file.name}")
    (licenses / "python-packages.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_notice(licenses: Path):
    (licenses / "README.txt").write_text(
        "Nicole Screen Reader redistributes the following third-party components.\n\n"
        "- Tesseract OCR (Apache-2.0): tesseract-LICENSE.txt\n"
        "- Kokoro-82M model and voices by hexgrad (Apache-2.0): https://huggingface.co/hexgrad/Kokoro-82M\n"
        "- Python runtime (PSF) and the packages listed in python-packages.txt, with their licence files.\n\n"
        "eSpeak NG is not included. If you install it yourself from\n"
        "https://github.com/espeak-ng/espeak-ng/releases, Nicole uses it to pronounce\n"
        "names and words that are missing from Kokoro's dictionary.\n",
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tesseract", type=Path, default=DEFAULT_TESSERACT, help="Tesseract install folder")
    parser.add_argument("--skip-worker", action="store_true", help="reuse the existing frozen worker")
    args = parser.parse_args()

    licenses = RESOURCES / "licenses"
    for name in ("tesseract", "kokoro", "licenses") + (() if args.skip_worker else ("worker",)):
        shutil.rmtree(RESOURCES / name, ignore_errors=True)
    licenses.mkdir(parents=True)

    bundle_kokoro(RESOURCES / "kokoro")
    bundle_tesseract(args.tesseract, RESOURCES / "tesseract", licenses)
    if not args.skip_worker:
        freeze_worker(RESOURCES / "worker")
    collect_python_licenses(licenses)
    write_notice(licenses)
    step(f"Done: {RESOURCES}")


if __name__ == "__main__":
    main()
