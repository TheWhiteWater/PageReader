#!/usr/bin/env python3
"""Download the models PageReader needs, from their official sources. Run by install.sh with .venv's Python.

  .venv/bin/python fetch_models.py             # English (always): Silero v3_en
  .venv/bin/python fetch_models.py ru          # English plus Russian: Silero v5_ru and RUAccent's data
  .venv/bin/python fetch_models.py --check ru  # only report and verify what is on disk; never downloads

Russian also needs its Python packages first: pip install -r requirements-ru.txt (install.sh --lang ru does both).

Silero TTS (models.silero.ai, CC BY-NC 4.0, see README): v3_en.pt / v5_ru.pt into the models folder
(paths.models_dir(): $PAGEREADER_MODELS, default models/ here). Each file is checked against the SHA-256 that
PageReader was tested with; set PAGEREADER_ALLOW_HASH_MISMATCH=1 to accept a file Silero has re-published.

RUAccent (Hugging Face repo ruaccent/accentuator, pinned commit, CC BY-NC-ND 4.0): the dictionaries and ONNX models
into the installed ruaccent package folder, where RUAccent().load() looks for them. Fetched here with
huggingface_hub because RUAccent 1.5.8.3's own downloader passes an argument huggingface_hub 1.x no longer accepts.
"""

import argparse
import hashlib
import os
import sys
import urllib.request

import paths


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify(lang, path, shown=None):
    """True when the file matches the tested hash (or a mismatch is explicitly allowed). `shown`: the name to print
    (a download is checked as <name>.part before it is renamed)."""
    got = sha256(path)
    path = shown or path
    if got == paths.MODEL_SHA256[lang]:
        print(f"  ok        {path} (sha256 matches)")
        return True
    if os.environ.get("PAGEREADER_ALLOW_HASH_MISMATCH") == "1":
        print(f"  accepted  {path}: sha256 {got} differs from the tested file (PAGEREADER_ALLOW_HASH_MISMATCH=1)")
        return True
    print(
        f"  MISMATCH  {path}: sha256 {got}, expected {paths.MODEL_SHA256[lang]}.\n"
        f"            Silero may have re-published it; set PAGEREADER_ALLOW_HASH_MISMATCH=1 to accept it."
    )
    return False


def silero(lang, check_only):
    path = paths.model_file(lang)
    if path.is_file():
        return verify(lang, path)
    if check_only:
        print(f"  missing   {path}")
        return False
    url = paths.MODEL_URLS[lang]
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    print(f"  download  {url}\n         -> {path}")
    with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as out:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        for block in iter(lambda: r.read(1 << 20), b""):
            out.write(block)
            done += len(block)
            if total:
                print(f"\r            {done >> 20} / {total >> 20} MB", end="", flush=True)
    print()
    if not verify(lang, part, shown=path):
        part.unlink()
        return False
    part.replace(path)
    return True


def ruaccent(check_only):
    d = paths.ruaccent_dir()
    if d is None:
        print("  missing   the ruaccent package: pip install -r requirements-ru.txt")
        return False
    files = paths.RUACCENT_FILES
    missing = [f for f in files if not (d / f).is_file()]
    if not missing:
        print(f"  ok        RUAccent data in {d} ({len(files)} files)")
        return True
    if check_only:
        print(f"  missing   {len(missing)} RUAccent files in {d}, e.g. {missing[0]}")
        return False
    from huggingface_hub import snapshot_download

    print(
        f"  download  huggingface.co/{paths.RUACCENT_REPO}@{paths.RUACCENT_REVISION[:10]} ({len(missing)} files)\n"
        f"         -> {d}"
    )
    snapshot_download(
        repo_id=paths.RUACCENT_REPO, revision=paths.RUACCENT_REVISION, allow_patterns=missing, local_dir=str(d)
    )
    still = [f for f in files if not (d / f).is_file()]
    if still:
        print(f"  FAILED    {len(still)} RUAccent files still missing, e.g. {still[0]}")
        return False
    print(f"  ok        RUAccent data in {d}")
    return True


# what each language needs besides its Silero model; a new language adds an entry if it needs more
EXTRA = {"ru": [("RUAccent data (CC BY-NC-ND 4.0, non-commercial use only)", ruaccent)]}


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Download and verify PageReader's models. English is always included.")
    ap.add_argument("langs", nargs="*", metavar="LANG", help=f"extra languages: {', '.join(paths.OPTIONAL_LANGS)}")
    ap.add_argument("--check", action="store_true", help="only verify what is on disk, download nothing")
    args = ap.parse_args(argv)
    bad = [lang for lang in args.langs if lang not in ("en", *paths.OPTIONAL_LANGS)]
    if bad:
        ap.error(f"unknown language {bad[0]!r}; known: en, {', '.join(paths.OPTIONAL_LANGS)}")
    args.langs = ["en"] + [lang for lang in paths.OPTIONAL_LANGS if lang in args.langs]
    return args


def main(argv=None):
    args = parse_args(argv)
    ok = True
    for lang in args.langs:
        print(f"{paths.LANG_NAMES[lang]}: Silero TTS model (CC BY-NC 4.0, non-commercial use only)")
        ok = silero(lang, args.check) and ok
        for title, fetch in EXTRA.get(lang, []):
            print(f"{paths.LANG_NAMES[lang]}: {title}")
            ok = fetch(args.check) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
