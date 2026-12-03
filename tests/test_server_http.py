"""HTTP behaviour of server.py through FastAPI's TestClient: the Host-header guard against DNS rebinding, and model
loading started by the app's lifespan (not by the deprecated on_event hooks).

    python -m pytest tests/test_server_http.py
"""

from probe import run

HOSTS = r"""
import json
from fastapi.testclient import TestClient

hosts = ["127.0.0.1:3610", "localhost:3610", "127.0.0.1", "localhost", "LOCALHOST:3610",
         "evil.example", "evil.example:3610", "127.0.0.1.evil.example", "localhost.evil.example:3610",
         "127.0.0.1:9999", "localhost:9999", "[::1]:3610", "0.0.0.0:3610", ""]
out = {}
with TestClient(server.app) as c:
    for h in hosts:
        out[h] = c.get("/health", headers={"host": h}).status_code
    # a CORS preflight from the extension, as Chrome sends it
    pre = c.options("/prefetch", headers={"host": "127.0.0.1:3610", "origin": "chrome-extension://" + "a" * 32,
                                          "access-control-request-method": "POST",
                                          "access-control-request-headers": "content-type"})
    out["preflight"] = [pre.status_code, pre.headers.get("access-control-allow-origin")]
print(json.dumps(out))
"""


def test_only_loopback_host_headers_are_served():
    out = run(HOSTS, {"PAGEREADER_PORT": "3610"})
    for ok in ("127.0.0.1:3610", "localhost:3610", "127.0.0.1", "localhost", "LOCALHOST:3610"):
        assert out[ok] == 200, (ok, out)
    for bad in (
        "evil.example",
        "evil.example:3610",
        "127.0.0.1.evil.example",
        "localhost.evil.example:3610",
        "127.0.0.1:9999",
        "localhost:9999",
        "[::1]:3610",
        "0.0.0.0:3610",
        "",
    ):
        assert out[bad] == 403, (bad, out)
    assert out["preflight"] == [200, "chrome-extension://" + "a" * 32], out


LIFESPAN = r"""
import json, time
from fastapi.testclient import TestClient

deprecated = len(server.app.router.on_startup) + len(server.app.router.on_shutdown)
before = server.ready.is_set()
with TestClient(server.app, base_url="http://127.0.0.1:3610") as c:
    for _ in range(200):
        if c.get("/health").json()["ready"]:
            break
        time.sleep(0.05)
    health = c.get("/health").json()
    r = c.post("/prefetch", json={"paragraphs": ["Hello there.", "Привет."], "session": "s"})
    ids = r.json()["ids"]
    en = c.get(f"/audio/{ids[0]}")
    ru = c.get(f"/audio/{ids[1]}")
print(json.dumps({"deprecated": deprecated, "ready_before": before, "health": health,
                  "en": [en.status_code, en.headers.get("content-type")], "ru": [ru.status_code, ru.json()]}))
"""


def test_lifespan_starts_loading_and_the_worker():
    out = run(LIFESPAN, {"PAGEREADER_PORT": "3610"})
    assert out["deprecated"] == 0, "startup must use the lifespan, not on_event"
    assert out["ready_before"] is False
    assert out["health"]["ready"] is True and out["health"]["langs"] == ["en"], out
    assert out["en"] == [200, "audio/wav"], out
    assert out["ru"][0] == 422 and "Russian is not installed" in out["ru"][1]["detail"], out
