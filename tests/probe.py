"""Runs a snippet against server.py in a fresh subprocess with torch and the Silero models stubbed out, so server
tests need neither torch nor model files. The snippet sees `server` (imported) and must print one JSON line.

English is "installed" (a stub model file), Russian is not (its model path does not exist), PAGEREADER_RU_DIR is unset.
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent

PRELUDE = r"""
import sys, types
import numpy as np

torch = types.ModuleType("torch")          # the server only calls set_num_threads; the stub model does the rest
torch.set_num_threads = lambda n: None
sys.modules["torch"] = torch


class StubModel:
    speakers = ["en_0", "en_1", "random"]

    def apply_tts(self, **kw):
        return types.SimpleNamespace(numpy=lambda: np.zeros(4800, dtype=np.float32))


import server
server.load_silero = lambda path: StubModel()
"""


def run(snippet, env_extra=None):
    with tempfile.TemporaryDirectory() as d:
        en = pathlib.Path(d) / "v3_en.pt"
        en.write_bytes(b"stub")
        env = {k: v for k, v in os.environ.items() if not k.startswith("PAGEREADER_")}
        env.update(
            {
                "PAGEREADER_EN_MODEL": str(en),
                "PAGEREADER_RU_MODEL": str(pathlib.Path(d) / "absent_v5_ru.pt"),
                "PAGEREADER_THREADS": "1",
            }
        )
        env.update(env_extra or {})
        r = subprocess.run(
            [sys.executable, "-B", "-c", PRELUDE + snippet],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert r.returncode == 0, r.stderr[-3000:]
        return json.loads(r.stdout.strip().splitlines()[-1])
