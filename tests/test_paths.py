"""Resolution order for the Russian text modules (translit, accent) and the Silero model files.

python -m pytest tests/        # or: python tests/test_paths.py
"""

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import paths  # noqa: E402


def make_repo(tmp):
    """A fake checkout: <tmp>/PageReader with its bundled ru/, next to an unrelated folder that also has the modules."""
    root = tmp / "PageReader"
    (root / "ru").mkdir(parents=True)
    for name in ("translit.py", "accent.py"):
        (root / "ru" / name).write_text("# bundled\n")
    (tmp / "Neighbour").mkdir()
    for name in ("translit.py", "accent.py"):
        (tmp / "Neighbour" / name).write_text("# not ours\n")
    return root


def test_ru_dir_setting_wins(tmp_path):
    root = make_repo(tmp_path)
    other = tmp_path / "Elsewhere"
    other.mkdir()
    (other / "translit.py").write_text("")
    (other / "accent.py").write_text("")
    assert paths.ru_text_dir({"PAGEREADER_RU_DIR": str(other)}, root) == other


def test_ru_dir_setting_without_modules_is_an_error(tmp_path):
    root = make_repo(tmp_path)
    empty = tmp_path / "Empty"
    empty.mkdir()
    try:
        paths.ru_text_dir({"PAGEREADER_RU_DIR": str(empty)}, root)
    except FileNotFoundError as e:
        assert "PAGEREADER_RU_DIR" in str(e)
    else:
        raise AssertionError("an explicit PAGEREADER_RU_DIR without translit.py must not fall back silently")


def test_bundled_ru_by_default_even_with_neighbouring_modules(tmp_path):
    root = make_repo(tmp_path)
    assert paths.ru_text_dir({}, root) == root / "ru"


def test_empty_ru_dir_setting_counts_as_unset(tmp_path):
    root = make_repo(tmp_path)
    assert paths.ru_text_dir({"PAGEREADER_RU_DIR": ""}, root) == root / "ru"


def test_real_repo_ships_vendored_modules():
    for name in ("translit.py", "accent.py"):
        assert (ROOT / "ru" / name).is_file(), name


# ---- Silero model files -------------------------------------------------------------------------
def test_model_explicit_file_env(tmp_path):
    f = tmp_path / "custom_ru.pt"
    f.write_bytes(b"x")
    assert paths.model_file("ru", {"PAGEREADER_RU_MODEL": str(f)}, tmp_path, silero_dir=None) == f


def test_model_from_models_dir_env(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    (d / "v3_en.pt").write_bytes(b"x")
    assert paths.model_file("en", {"PAGEREADER_MODELS": str(d)}, tmp_path, silero_dir=None) == d / "v3_en.pt"


def test_model_default_dir_is_repo_models(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "v5_ru.pt").write_bytes(b"x")
    assert paths.model_file("ru", {}, tmp_path, silero_dir=None) == tmp_path / "models" / "v5_ru.pt"


def test_model_falls_back_to_silero_package_folder(tmp_path):
    pkg = tmp_path / "site" / "silero" / "model"
    pkg.mkdir(parents=True)
    (pkg / "v5_ru.pt").write_bytes(b"x")
    assert paths.model_file("ru", {}, tmp_path, silero_dir=pkg) == pkg / "v5_ru.pt"


def test_model_missing_points_at_models_dir(tmp_path):
    assert paths.model_file("en", {}, tmp_path, silero_dir=None) == tmp_path / "models" / "v3_en.pt"


# ---- which languages are installed --------------------------------------------------------------
def make_models(tmp, en=True, ru=False, ruaccent=False):
    """A fake checkout with models/ and a fake ruaccent package folder; returns (root, ruaccent_dir)."""
    root = make_repo(tmp)
    (root / "models").mkdir()
    if en:
        (root / "models" / "v3_en.pt").write_bytes(b"x")
    if ru:
        (root / "models" / "v5_ru.pt").write_bytes(b"x")
    pkg = tmp / "site" / "ruaccent"
    pkg.mkdir(parents=True)
    if ruaccent:
        for f in paths.RUACCENT_FILES:
            (pkg / f).parent.mkdir(parents=True, exist_ok=True)
            (pkg / f).write_bytes(b"x")
    return root, pkg


def langs(root, pkg, environ=None):
    return paths.available_langs(environ or {}, root, silero_dir=None, ruaccent_dir=pkg)


def test_english_only_by_default(tmp_path):
    root, pkg = make_models(tmp_path, en=True)
    assert langs(root, pkg) == ["en"]


def test_english_and_russian_when_everything_is_there(tmp_path):
    root, pkg = make_models(tmp_path, en=True, ru=True, ruaccent=True)
    assert langs(root, pkg) == ["en", "ru"]


def test_russian_model_without_ruaccent_data_is_not_installed(tmp_path):
    root, pkg = make_models(tmp_path, en=True, ru=True, ruaccent=False)
    assert langs(root, pkg) == ["en"]
    ok, why = paths.lang_status("ru", {}, root, silero_dir=None, ruaccent_dir=pkg)
    assert not ok and "RUAccent" in why


def test_russian_without_ruaccent_package_is_not_installed(tmp_path):
    root, _ = make_models(tmp_path, en=True, ru=True)
    ok, why = paths.lang_status("ru", {}, root, silero_dir=None, ruaccent_dir=None)
    assert not ok and "ruaccent" in why.lower()


def test_ruaccent_without_russian_model_is_not_installed(tmp_path):
    root, pkg = make_models(tmp_path, en=True, ru=False, ruaccent=True)
    ok, why = paths.lang_status("ru", {}, root, silero_dir=None, ruaccent_dir=pkg)
    assert not ok and "v5_ru.pt" in why


def test_bad_ru_dir_setting_makes_russian_unavailable_not_a_crash(tmp_path):
    root, pkg = make_models(tmp_path, en=True, ru=True, ruaccent=True)
    env = {"PAGEREADER_RU_DIR": str(tmp_path / "nowhere")}
    assert langs(root, pkg, env) == ["en"]


def test_no_english_model_means_no_languages(tmp_path):
    root, pkg = make_models(tmp_path, en=False, ru=True, ruaccent=True)
    assert langs(root, pkg) == []


def test_optional_languages_are_known():
    assert paths.OPTIONAL_LANGS == ["ru"]
    assert set(paths.MODEL_FILES) == {"en", *paths.OPTIONAL_LANGS}


if __name__ == "__main__":  # no pytest: run every test_* by hand
    import tempfile
    import traceback

    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                if fn.__code__.co_argcount:
                    with tempfile.TemporaryDirectory() as d:
                        fn(pathlib.Path(d))
                else:
                    fn()
                print("ok  ", name)
            except Exception:
                failed += 1
                print("FAIL", name)
                traceback.print_exc()
    sys.exit(1 if failed else 0)
