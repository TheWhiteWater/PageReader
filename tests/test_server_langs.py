"""Without Russian installed, the server must not import the Russian pipeline (translit, accent, RUAccent,
transformers) at all, and must report English only.

    python -m pytest tests/test_server_langs.py
"""

from probe import run

RUSSIAN = ("translit", "accent", "ruaccent", "transformers")


def test_english_only_server_never_imports_the_russian_pipeline():
    out = run(f"""
import json
names = {RUSSIAN!r}
at_start = sorted(m for m in names if m in sys.modules)
server.load_models()
print(json.dumps({{
    "imported_at_start": at_start,
    "imported_after_load": sorted(m for m in names if m in sys.modules),
    "ready": server.ready.is_set(), "error": server.load_error, "health": server.health(),
}}))
""")
    assert out["ready"] is True, out
    assert out["imported_at_start"] == [], out
    assert out["imported_after_load"] == [], out
    assert out["health"]["langs"] == ["en"], out["health"]
    assert "ru" in out["health"]["unavailable"], out["health"]


if __name__ == "__main__":
    test_english_only_server_never_imports_the_russian_pipeline()
    print("ok   test_english_only_server_never_imports_the_russian_pipeline")
