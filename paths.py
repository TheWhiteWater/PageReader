"""Where PageReader finds its Silero model files and its Russian text pipeline, and which languages are installed.

Kept free of heavy imports (no torch, no fastapi) so the installer, the native host and the tests can use it.

Russian text modules (translit.py, accent.py):
  1. $PAGEREADER_RU_DIR, when set and not empty: a folder with your own translit.py and accent.py. It must
     contain translit.py: an explicit setting never falls back.
  2. ru/ in this checkout, the bundled copy.

Silero model files (v5_ru.pt for Russian, v3_en.pt for English), first match wins:
  1. $PAGEREADER_RU_MODEL / $PAGEREADER_EN_MODEL: an explicit file (returned even if missing, so the error
     names it).
  2. $PAGEREADER_MODELS/<file>, default models/ in this checkout (install.sh downloads there).
  3. the model/ folder of an installed `silero` pip package, where silero_tts() caches its downloads.
  Nothing found: the path under the models folder, so the caller can say what is missing.

Languages: English is always installed (its model is required). Russian is optional and counts as installed when
its Silero model, the ruaccent package with its downloaded data, and translit.py/accent.py are all found. Another
Silero language would be added to MODEL_FILES/MODEL_URLS/MODEL_SHA256 and OPTIONAL_LANGS, given a
requirements-<lang>.txt and a branch in lang_status(), and wired into server.py's synthesis.
"""

import importlib.util
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent
MODEL_FILES = {"en": "v3_en.pt", "ru": "v5_ru.pt"}
OPTIONAL_LANGS = ["ru"]  # installed with `install.sh --lang <lang>`; English is always there
LANG_NAMES = {"en": "English", "ru": "Russian"}
# Official Silero download URLs (from snakers4/silero-models models.yml) and the SHA-256 of the files PageReader
# was tested with.
MODEL_URLS = {
    "en": "https://models.silero.ai/models/tts/en/v3_en.pt",
    "ru": "https://models.silero.ai/models/tts/ru/v5_ru.pt",
}
MODEL_SHA256 = {
    "en": "02b71034d9f13bc4001195017bac9db1c6bb6115e03fea52983e8abcff13b665",
    "ru": "7ba04d42340fe0398042eed2e0d12d62e23096d626b1b9feff4dcb1309197ab4",
}

# RUAccent's data on Hugging Face, pinned, and exactly the files RUAccent.load(omograph_model_size="turbo3.1",
# use_dictionary=True, tiny_mode=False) reads (accent.py loads it that way). They live in the ruaccent package folder.
RUACCENT_REPO = "ruaccent/accentuator"
RUACCENT_REVISION = "b78ae5ea1e62beaf138bed1865cd8c3b0b5ca855"
RUACCENT_FILES = [
    "dictionary/accents.json.gz",
    "dictionary/accents_nn.json.gz",
    "dictionary/omographs.json.gz",
    "dictionary/yo_homographs.json.gz",
    "dictionary/yo_words.json.gz",
    "dictionary/rule_engine/accents.json",
    "dictionary/rule_engine/forms.json",
    "koziev/rulemma/rulemma.dat",
    "koziev/rulemma/rulemma.py",
    "koziev/rupostagger/__init__.py",
    "koziev/rupostagger/rupostagger.config",
    "koziev/rupostagger/rupostagger.model",
    "koziev/rupostagger/rupostagger.py",
    "koziev/rupostagger/rusyllab.py",
    "koziev/rupostagger/ruword2tags.dat",
    "koziev/rupostagger/ruword2tags.py",
    "koziev/rupostagger/database/ruword2tags.db",
    "nn/nn_accent/big.onnx",
    "nn/nn_accent/config.json",
    "nn/nn_accent/model.onnx",
    "nn/nn_accent/ort_config.json",
    "nn/nn_accent/special_tokens_map.json",
    "nn/nn_accent/tokenizer_config.json",
    "nn/nn_accent/vocab.txt",
    "nn/nn_omograph/turbo3.1/added_tokens.json",
    "nn/nn_omograph/turbo3.1/config.json",
    "nn/nn_omograph/turbo3.1/merges.txt",
    "nn/nn_omograph/turbo3.1/model.onnx",
    "nn/nn_omograph/turbo3.1/special_tokens_map.json",
    "nn/nn_omograph/turbo3.1/tokenizer.json",
    "nn/nn_omograph/turbo3.1/tokenizer_config.json",
    "nn/nn_omograph/turbo3.1/vocab.json",
    "nn/nn_stress_usage_predictor/config.json",
    "nn/nn_stress_usage_predictor/model.onnx",
    "nn/nn_stress_usage_predictor/special_tokens_map.json",
    "nn/nn_stress_usage_predictor/tokenizer.json",
    "nn/nn_stress_usage_predictor/tokenizer_config.json",
    "nn/nn_stress_usage_predictor/vocab.txt",
    "nn/nn_yo_homograph_resolver/config.json",
    "nn/nn_yo_homograph_resolver/model.onnx",
    "nn/nn_yo_homograph_resolver/special_tokens_map.json",
    "nn/nn_yo_homograph_resolver/tokenizer.json",
    "nn/nn_yo_homograph_resolver/tokenizer_config.json",
    "nn/nn_yo_homograph_resolver/vocab.txt",
]
HOWTO = "see 'Adding a second language' in the README"


def _has_pipeline(d):
    return (d / "translit.py").is_file()


def ru_text_dir(environ=None, root=None):
    """Folder to put on sys.path for `import translit, accent` (see the module docstring for the order)."""
    environ = os.environ if environ is None else environ
    root = ROOT if root is None else pathlib.Path(root)
    explicit = environ.get("PAGEREADER_RU_DIR", "")
    if explicit:
        d = pathlib.Path(explicit).expanduser()
        if not _has_pipeline(d):
            raise FileNotFoundError(f"PAGEREADER_RU_DIR={explicit} has no translit.py; unset it to use the bundled ru/")
        return d
    return root / "ru"


def models_dir(environ=None, root=None):
    environ = os.environ if environ is None else environ
    root = ROOT if root is None else pathlib.Path(root)
    return pathlib.Path(environ.get("PAGEREADER_MODELS") or root / "models").expanduser()


def _package_dir(name):
    """Folder of an installed package, found without importing it."""
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.origin:
        return None
    return pathlib.Path(spec.origin).parent


def ruaccent_dir():
    return _package_dir("ruaccent")


def silero_package_dir():
    """model/ of an installed silero pip package (its __init__ pulls in torch, so it is not imported)."""
    d = _package_dir("silero")
    return d / "model" if d else None


def model_file(lang, environ=None, root=None, silero_dir="auto"):
    """Path of the Silero model for `lang` ('ru' or 'en'); see the module docstring for the order."""
    environ = os.environ if environ is None else environ
    name = MODEL_FILES[lang]
    explicit = environ.get(f"PAGEREADER_{lang.upper()}_MODEL", "")
    if explicit:
        return pathlib.Path(explicit).expanduser()
    primary = models_dir(environ, root) / name
    if primary.is_file():
        return primary
    pkg = silero_package_dir() if silero_dir == "auto" else silero_dir
    if pkg is not None and (pathlib.Path(pkg) / name).is_file():
        return pathlib.Path(pkg) / name
    return primary


def lang_status(lang, environ=None, root=None, silero_dir="auto", ruaccent_dir="auto"):
    """(installed, reason): whether `lang` can be spoken, and if not, what is missing. Imports nothing heavy."""
    model = model_file(lang, environ, root, silero_dir)
    if not model.is_file():
        how = "run install.sh" if lang == "en" else f"run install.sh --lang {lang}; {HOWTO}"
        return False, f"no Silero model {model} ({how})"
    if lang == "ru":
        try:
            ru_text_dir(environ, root)
        except FileNotFoundError as e:
            return False, str(e)
        pkg = _package_dir("ruaccent") if ruaccent_dir == "auto" else ruaccent_dir
        if pkg is None:
            return False, f"the ruaccent package is not installed (run install.sh --lang ru; {HOWTO})"
        missing = [f for f in RUACCENT_FILES if not (pathlib.Path(pkg) / f).is_file()]
        if missing:
            return False, (
                f"RUAccent data missing in {pkg}: {len(missing)} files, e.g. {missing[0]} "
                f"(run install.sh --lang ru; {HOWTO})"
            )
    return True, ""


def available_langs(environ=None, root=None, silero_dir="auto", ruaccent_dir="auto"):
    """Installed languages, English first; empty when even English is missing."""
    if not lang_status("en", environ, root, silero_dir, ruaccent_dir)[0]:
        return []
    return ["en"] + [lang for lang in OPTIONAL_LANGS if lang_status(lang, environ, root, silero_dir, ruaccent_dir)[0]]
