"""Every message key the extension uses exists in every locale, placeholders match, and no Russian text is left
hard-coded in the extension's scripts or popup (Russian lives in _locales/ru).

    python -m pytest tests/test_extension_i18n.py
"""

import json
import pathlib
import re

EXT = pathlib.Path(__file__).resolve().parent.parent / "extension"
LOCALES = {d.name: json.loads((d / "messages.json").read_text(encoding="utf-8")) for d in (EXT / "_locales").iterdir()}


STATES = {"paused", "playing", "idle", "done", "error", "loading", "ok", "down", "auto"}  # values, not keys


def tr_calls(src):
    """The argument text of every tr(...) call, with nested parentheses."""
    for m in re.finditer(r"\btr\(", src):
        depth, i = 1, m.end()
        while depth and i < len(src):
            depth += {"(": 1, ")": -1}.get(src[i], 0)
            i += 1
        yield src[m.end() : i - 1]


def used_keys():
    keys = {"noteSkipped"} | {f"lang_{lang}" for lang in ("en", "ru")}  # built from data: s.note.key, `lang_${l}`
    for f in ("background.js", "popup.js"):
        for args in tr_calls((EXT / f).read_text(encoding="utf-8")):
            keys |= set(re.findall(r"'(\w+)'", args)) - STATES
    html = (EXT / "popup.html").read_text(encoding="utf-8")
    keys |= set(re.findall(r'data-i18n(?:-title|-aria)?="(\w+)"', html))
    keys |= set(re.findall(r"__MSG_(\w+)__", (EXT / "manifest.json").read_text(encoding="utf-8")))
    return keys


def test_locales_present_and_english_default():
    assert {"en", "ru"} <= set(LOCALES)
    assert json.loads((EXT / "manifest.json").read_text())["default_locale"] == "en"


def test_every_used_key_exists_everywhere():
    keys = used_keys()
    assert len(keys) > 40
    for loc, msgs in LOCALES.items():
        missing = sorted(k for k in keys if k not in msgs)
        assert not missing, (loc, missing)


def test_locales_have_the_same_keys_and_placeholders():
    en = LOCALES["en"]
    for loc, msgs in LOCALES.items():
        assert set(msgs) == set(en), loc
        for k, m in msgs.items():
            assert set(m.get("placeholders", {})) == set(en[k].get("placeholders", {})), (loc, k)
            for name in re.findall(r"\$(\w+)\$", m["message"]):
                assert name.lower() in m.get("placeholders", {}), (loc, k, name)


def test_no_hard_coded_russian_in_scripts_or_popup():
    cyr = re.compile(r"[А-Яа-яЁё]")
    for f in ("background.js", "popup.js", "content.js", "offscreen.js", "popup.html"):
        for n, line in enumerate((EXT / f).read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("//")[0] if f.endswith(".js") else line
            assert not cyr.search(code), f"{f}:{n}: {line.strip()}"
