"""Option parsing of install.sh (via --dry-run, which changes nothing) and fetch_models.py.

python -m pytest tests/test_install.py
"""

import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fetch_models  # noqa: E402
import paths  # noqa: E402


def dry(*args):
    return subprocess.run(
        ["sh", str(ROOT / "install.sh"), "--dry-run", *args], capture_output=True, text=True, timeout=60
    )


def plan(*args):
    r = dry(*args)
    assert r.returncode == 0, r.stderr
    return dict(line.split(": ", 1) for line in r.stdout.strip().splitlines() if ": " in line)


def test_default_install_is_english_only():
    p = plan()
    assert p["languages"] == "en"
    assert p["requirements"] == "requirements.txt"
    assert p["native host"] == "yes" and p["systemd unit"] == "no"


def test_lang_ru_adds_russian_requirements_and_models():
    for args in (["--lang", "ru"], ["--lang=ru"]):
        p = plan(*args)
        assert p["languages"] == "en ru", args
        assert p["requirements"] == "requirements.txt requirements-ru.txt", args


def test_lang_ru_twice_is_once():
    assert plan("--lang", "ru", "--lang", "ru")["languages"] == "en ru"


def test_other_flags():
    p = plan("--no-native", "--service")
    assert p["native host"] == "no" and p["systemd unit"] == "yes"


def test_unknown_language_is_refused():
    r = dry("--lang", "xx")
    assert r.returncode == 2 and "xx" in r.stderr


def test_lang_without_value_is_refused():
    r = dry("--lang")
    assert r.returncode == 2


def test_english_cannot_be_dropped():
    assert dry("--no-en").returncode == 2


def test_shell_language_list_matches_paths():
    src = (ROOT / "install.sh").read_text()
    m = re.search(r'^OPTIONAL_LANGS="([^"]*)"', src, re.M)
    assert m and m.group(1).split() == paths.OPTIONAL_LANGS


def test_every_optional_language_has_a_requirements_file():
    for lang in paths.OPTIONAL_LANGS:
        assert (ROOT / f"requirements-{lang}.txt").is_file(), lang


def test_fetch_models_args():
    assert fetch_models.parse_args([]).langs == ["en"]
    assert fetch_models.parse_args(["ru"]).langs == ["en", "ru"]
    assert fetch_models.parse_args(["ru", "en", "ru"]).langs == ["en", "ru"]
    a = fetch_models.parse_args(["--check", "ru"])
    assert a.check and a.langs == ["en", "ru"]


def test_fetch_models_refuses_unknown_language():
    try:
        fetch_models.parse_args(["xx"])
    except SystemExit as e:
        assert e.code == 2
    else:
        raise AssertionError("unknown language accepted")


def test_native_host_name_is_the_same_everywhere():
    name = "io.github.thewhitewater.pagereader"
    bg = (ROOT / "extension" / "background.js").read_text()
    sh = (ROOT / "native" / "install.sh").read_text()
    assert f"const HOST = '{name}';" in bg
    assert f'"name": "{name}"' in sh and f"{name}.json" in sh


def native_install(tmp_path, **env):
    """native/install.sh with HOME pointing into tmp_path, so the real ~/.config is never touched."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    r = subprocess.run(
        ["sh", str(ROOT / "native" / "install.sh"), "a" * 32],
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": "/usr/bin:/bin", "HOME": str(home), **env},
    )
    assert r.returncode == 0, r.stderr
    return home


def check_manifest(path):
    m = json.loads(path.read_text())
    assert m["name"] == "io.github.thewhitewater.pagereader"
    assert m["path"] == str(ROOT / "native" / "pagereader_host.py")
    assert m["allowed_origins"] == ["chrome-extension://" + "a" * 32 + "/"]


def test_native_host_goes_to_each_browser_config(tmp_path):
    (tmp_path / "home" / ".config" / "chromium").mkdir(parents=True)
    home = native_install(tmp_path)
    check_manifest(home / ".config/chromium/NativeMessagingHosts/io.github.thewhitewater.pagereader.json")
    assert not (home / ".config" / "google-chrome").exists()


def test_native_host_dir_can_be_given(tmp_path):
    (tmp_path / "home" / ".config" / "chromium").mkdir(parents=True)
    hosts = tmp_path / "profile" / "NativeMessagingHosts"
    home = native_install(tmp_path, NATIVE_HOSTS_DIR=str(hosts))
    check_manifest(hosts / "io.github.thewhitewater.pagereader.json")
    assert not (home / ".config/chromium/NativeMessagingHosts").exists()


def test_extension_default_server_matches_server_and_manifest():
    bg = (ROOT / "extension" / "background.js").read_text()
    manifest = json.loads((ROOT / "extension" / "manifest.json").read_text())
    port = re.search(r'PAGEREADER_PORT", "(\d+)"', (ROOT / "server.py").read_text()).group(1)
    assert f"const DEFAULT_SERVER = 'http://127.0.0.1:{port}';" in bg
    assert f"http://127.0.0.1:{port}/*" in manifest["host_permissions"]
