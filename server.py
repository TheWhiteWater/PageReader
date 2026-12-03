#!/usr/bin/env python3
"""PageReader: local TTS server for the Chrome extension.

  .venv/bin/python server.py             # http://127.0.0.1:3610, loopback only (install.sh makes .venv)

Languages: English is always installed; Russian is optional (`install.sh --lang ru`) and is loaded only when
paths.lang_status("ru") finds its model, RUAccent and its data, and translit/accent. Without it, nothing of the
Russian pipeline is imported (no translit, accent, RUAccent, transformers).

Each paragraph gets a language: "auto" decides by script (Latin vs Cyrillic letters; no letters -> the page's
language hint if installed, else English), or the caller forces an installed language. A paragraph whose language
is not installed is not synthesised: /prefetch still returns its id and language, and /audio answers 422 with
"... is not installed", so the extension can skip it and say why.
  en: Silero v3_en (48 kHz), numbers spelled out in English first.
  ru: translit.transliterate (Latin and digits to Cyrillic, name stress) -> accent.accent (RUAccent, context
      stress and yo) -> Silero v5 ru (xenia, 48 kHz). translit and accent come from paths.ru_text_dir():
      $PAGEREADER_RU_DIR when set, else the bundled ru/.
One engine for every language: Silero. Model files are found by paths.model_file() and never downloaded here
(install.sh fetches them). Models load once, in a background thread started by the app's lifespan, so /health
answers at once.

Only requests whose Host header is 127.0.0.1 or localhost (optionally with this server's port) are served; anything
else gets 403. Binding to loopback is not enough on its own: a web page could point its own domain name at 127.0.0.1
(DNS rebinding) and read the server through it.

  GET  /health                 {"ok", "ready", "langs", "unavailable", "queue", "error", ...}; ready=false while
                               models load; "langs" = installed languages; "unavailable" = {lang: what is missing};
                               "error" says why when loading failed
  POST /prefetch               {"paragraphs": [...], "session": "...", "lang"?: "auto"|"en"|"ru", "hint"?: "en-US"}
                               -> {"ids": [...], "langs": [...], "voices": [...], "installed": [...]}; registers
                               every paragraph in order, a new session drops the old queue
  GET  /audio/{id}             the WAV for a queued paragraph; waits until it is synthesised and moves it
                               to the front of the queue (so a skip ahead is served first); 422 when the
                               paragraph's language is not installed
  POST /synth                  {"text": "...", "lang"?} -> WAV; one paragraph, served first (422 as above)
  GET  /                       a tiny test page: paste text, listen (same origin, no extension needed)

Finished paragraphs stay in an in-memory LRU cache, so the same page
replays without synthesis. Key: sha1(language, voice, text).
"""

import collections
import contextlib
import hashlib
import io
import logging
import os
import pathlib
import re
import sys
import threading
import time

import numpy as np
from num2words import num2words
import soundfile as sf
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

import paths

HERE = pathlib.Path(__file__).resolve().parent
HOST, PORT = "127.0.0.1", int(os.environ.get("PAGEREADER_PORT", "3610"))
SPEAKER = os.environ.get("PAGEREADER_SPEAKER", "xenia")  # Silero v5_ru voice
EN_VOICE = os.environ.get("PAGEREADER_EN_VOICE", "en_0")  # Silero v3_en voice: en_0 .. en_117
# Each English paragraph is brought to xenia's active-speech level (measured: about -19 dBFS RMS) with the
# peak under -1 dBFS, so switching language mid-page does not jump in volume.
EN_TARGET_DB = float(os.environ.get("PAGEREADER_EN_TARGET_DB", "-19"))
SR = 48000
PAUSE = 0.25  # between sentence chunks of one long paragraph
MAX_CHUNK = 700  # characters per Silero call; longer paragraphs are split at sentence ends
CACHE_BYTES = 400 * 1024 * 1024
# Paragraphs synthesised ahead of the one being fetched. Queueing a whole article at once would keep a core busy
# for minutes on long pages while only one paragraph is being heard.
AHEAD = int(os.environ.get("PAGEREADER_AHEAD", "4"))
THREADS = int(os.environ.get("PAGEREADER_THREADS", "8"))

log = logging.getLogger("pagereader")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

translit = accent = None  # the Russian text pipeline, imported by load_russian() only when Russian is installed

# ---- state --------------------------------------------------------------------------------------
ready = threading.Event()
load_error = ""  # set when the models could not be loaded; shown by /health
models = {}  # language -> loaded Silero model; "en" always, "ru" when installed
unavailable = {}  # language -> why it is not available (shown by /health)
DEFAULT_VOICE = {"en": EN_VOICE, "ru": SPEAKER}
lock = threading.Condition()


class Job:
    __slots__ = ("id", "text", "lang", "voice", "state", "wav", "error", "done", "seconds")

    def __init__(self, id, text, lang, voice):
        self.id, self.text, self.lang, self.voice = id, text, lang, voice
        self.state, self.wav, self.error, self.seconds = "pending", b"", "", 0.0
        self.done = threading.Event()


jobs = collections.OrderedDict()  # id -> Job, LRU by last access (done jobs hold their WAV)
pending = collections.deque()  # ids waiting for the worker, in play order
current_session = None
session_order = []  # ids of the current page in reading order
session_index = {}  # id -> position in session_order
cache_bytes = 0


def installed():
    """Languages that can be spoken now, English first."""
    return [lang for lang in ("en", *paths.OPTIONAL_LANGS) if lang in models]


def voices():
    """Voices per language, as the models list them ('random' left out: it changes every call)."""
    return {lang: [v for v in models[lang].speakers if v != "random"] for lang in installed()}


def effective(lang, voice=None):
    """(language, voice) a paragraph is really read with; an unknown voice falls back to the language's default.
    A language that is not installed keeps its name (the job is marked unsupported)."""
    default = DEFAULT_VOICE.get(lang, "")
    return lang, voice if voice in voices().get(lang, []) else default


def not_installed(lang):
    return f"{paths.LANG_NAMES.get(lang, lang)} is not installed on this server: {paths.HOWTO}"


def job_id(text, lang, voice):
    return hashlib.sha1(f"{lang}:{voice}\0{text}".encode("utf-8")).hexdigest()[:20]


def touch(job):
    jobs.move_to_end(job.id)


def evict():
    global cache_bytes
    while cache_bytes > CACHE_BYTES and jobs:
        for jid, j in list(jobs.items()):
            if j.state == "done" and jid not in pending:
                cache_bytes -= len(j.wav)
                del jobs[jid]
                break
        else:
            return


# ---- synthesis ----------------------------------------------------------------------------------
LAT = re.compile(r"[A-Za-z]")
CYR = re.compile(r"[А-Яа-яЁё]")


def detect(text, hint="en"):
    """'en' when Latin letters make up more than half of the letters, else 'ru'; no letters -> the page's hint.
    A Russian paragraph full of English names stays Russian: translit reads the names."""
    lat, cyr = len(LAT.findall(text)), len(CYR.findall(text))
    if lat + cyr == 0:
        return hint
    return "en" if lat > cyr else "ru"


def resolve(text, mode, hint):
    """The language a paragraph is read in: a forced installed language, else by its letters. A paragraph without
    letters takes the page's language if installed, else English. May name a language that is not installed."""
    langs = installed() or ["en"]
    if mode in langs:
        return mode
    page = next((lang for lang in langs if (hint or "").lower().startswith(lang)), langs[0])
    return detect(text, page)


SENT_END = re.compile(r"(?<=[.!?…»”\"])\s+")


def split_long(text, limit=MAX_CHUNK):
    """Cut a paragraph longer than `limit` at sentence ends (Silero is happiest below ~1000 chars). A piece with
    no sentence end in reach (terminal output, code, long lists) is cut at the last space before the limit:
    Silero refuses such text whole ("probably it's too long")."""
    if len(text) <= limit:
        return [text]
    pieces = []
    for sent in SENT_END.split(text):
        while len(sent) > limit:
            cut = sent.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            pieces.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if sent:
            pieces.append(sent)
    out, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + len(piece) + 1 > limit:
            out.append(cur)
            cur = piece
        else:
            cur = f"{cur} {piece}".strip()
    if cur:
        out.append(cur)
    return out


def clean(text):
    text = re.sub(r"[​‌‍﻿­]", "", text)  # zero-width, soft hyphen
    text = re.sub(r"\s+", " ", text).strip()
    return text


def synthesize(text, lang, voice):
    """Paragraph -> (float32 mono, sample rate)."""
    return SYNTH[lang](text, voice), SR


YEAR = re.compile(r"(?<![\d.,])(1[1-9]\d\d|20\d\d)(?![\d.,]\d)")
NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")


def english_numbers(text):
    """Silero v3_en drops digits: years as years (2015 -> twenty fifteen), the rest as cardinals."""
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)  # 25,000 -> 25000
    text = re.sub(r"(\d)\s?%", r"\1 percent", text).replace("&", " and ")
    text = YEAR.sub(lambda m: num2words(int(m.group(1)), lang="en", to="year"), text)

    def card(m):
        raw = m.group(0)
        return num2words(float(raw) if "." in raw else int(raw), lang="en")

    return NUMBER.sub(card, text)


def synthesize_en(text, voice=None):
    text = english_numbers(clean(text))
    text = CYR.sub("", text)  # stray Cyrillic: v3_en has no letters for it
    chunks = []
    for part in split_long(text):
        if not LAT.search(part):
            continue
        a = models["en"].apply_tts(text=part, speaker=voice or EN_VOICE, sample_rate=SR).numpy()
        chunks += [a, np.zeros(int(PAUSE * SR), dtype=np.float32)]
    if not chunks:
        return np.zeros(int(0.3 * SR), dtype=np.float32)
    return match_level(np.concatenate(chunks[:-1]), SR)


def match_level(a, sr, target_db=None, peak=0.89):
    """Gain so the RMS of the speech frames (30 ms, above -45 dBFS) hits target_db; never past `peak`."""
    target_db = EN_TARGET_DB if target_db is None else target_db
    f = int(0.03 * sr)
    n = len(a) // f
    if n == 0 or not np.any(a):
        return a
    rms = np.sqrt((a[: n * f].reshape(n, f) ** 2).mean(1))
    act = rms[rms > 10 ** (-45 / 20)]
    if not len(act):
        return a
    gain = min(10 ** (target_db / 20) / float(np.sqrt((act**2).mean())), peak / float(np.abs(a).max()))
    return (a * gain).astype(np.float32)


def synthesize_ru(text, voice=None):
    """Paragraph -> float32 mono at SR: translit, then RUAccent, then Silero; stress and yo always."""
    text = clean(text)
    text = translit.transliterate(text)
    chunks = []
    for part in split_long(text):
        if not CYR.search(part):
            continue
        marked = accent.accent(part)
        a = (
            models["ru"]
            .apply_tts(text=marked, speaker=voice or SPEAKER, sample_rate=SR, put_accent=True, put_yo=True)
            .numpy()
        )
        chunks += [a, np.zeros(int(PAUSE * SR), dtype=np.float32)]
    if not chunks:
        return np.zeros(int(0.3 * SR), dtype=np.float32)
    return np.concatenate(chunks[:-1])


SYNTH = {"en": synthesize_en, "ru": synthesize_ru}  # a new language adds its function here


def to_wav(audio, sr):
    buf = io.BytesIO()
    sf.write(buf, audio, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def worker():
    global cache_bytes
    import torch

    torch.set_num_threads(THREADS)
    while True:
        with lock:
            while not pending:
                lock.wait()
            job = jobs[pending.popleft()]
            job.state = "running"
        t0 = time.time()
        try:
            audio_, sr = synthesize(job.text, job.lang, job.voice)
            wav = to_wav(audio_, sr)
            with lock:
                job.wav, job.state, job.seconds = wav, "done", len(audio_) / sr
                cache_bytes += len(wav)
                evict()
            log.info(
                "synth %s %s/%s %5.2fs -> %5.1fs audio  %.40r",
                job.id,
                job.lang,
                job.voice,
                time.time() - t0,
                job.seconds,
                job.text,
            )
        except Exception as e:  # a bad paragraph must not stop the page
            with lock:
                job.state, job.error = "error", f"{type(e).__name__}: {e}"
            log.exception("synth failed for %r", job.text[:80])
        job.done.set()


def enqueue(text, lang, voice=None, front=False, queue=True):
    """Register a paragraph; returns its Job. Done jobs are reused, pending ones can be moved to the front.
    queue=False only registers it: the reading window (want) decides when it is synthesised."""
    lang, voice = effective(lang, voice)
    jid = job_id(text, lang, voice)
    with lock:
        job = jobs.get(jid)
        if job is None or job.state == "error":
            job = jobs[jid] = Job(jid, text, lang, voice)
            if lang not in models:  # never synthesised: /audio answers 422 with the reason
                job.state, job.error = "unsupported", not_installed(lang)
                job.done.set()
        touch(job)
        if job.state == "pending" and queue:
            if jid in pending:
                if front and pending[0] != jid:
                    pending.remove(jid)
                    pending.appendleft(jid)
            else:
                (pending.appendleft if front else pending.append)(jid)
            lock.notify()
    return job


def want(idx):
    """Put paragraphs idx .. idx+AHEAD of the current page at the front of the queue, in reading order.
    Nothing is dropped: a paragraph the player is already waiting for must stay queued. Call under `lock`."""
    for jid in reversed(session_order[idx : idx + AHEAD + 1]):
        job = jobs.get(jid)
        if job is None or job.state != "pending":
            continue
        if jid in pending:
            pending.remove(jid)
        pending.appendleft(jid)
    lock.notify()


def load_silero(path):
    """A Silero TTS model from its .pt file (a torch.package), the way silero_tts() loads it, minus the download."""
    from torch import package

    return package.PackageImporter(str(path)).load_pickle("tts_models", "model")


def load_models():
    """English first (required), then each optional language that is installed. Russian failing to load leaves
    an English-only server, with the reason in /health "unavailable"."""
    global load_error
    t0 = time.time()
    try:
        import torch

        torch.set_num_threads(THREADS)
        load_english()
    except Exception as e:
        load_error = f"{type(e).__name__}: {e}"
        log.exception("models failed to load")
        return
    for lang in paths.OPTIONAL_LANGS:
        ok, why = paths.lang_status(lang)
        if not ok:
            unavailable[lang] = why
            log.debug("%s not installed: %s", paths.LANG_NAMES[lang], why)  # optional: not news at every start
            continue
        try:
            LOADERS[lang]()
        except Exception as e:
            unavailable[lang] = f"failed to load: {type(e).__name__}: {e}"
            log.exception("%s failed to load; serving without it", paths.LANG_NAMES[lang])
    ready.set()
    log.info("ready in %.1fs total, languages: %s", time.time() - t0, ", ".join(installed()))


def load_english():
    """Silero v3_en; required."""
    path = paths.model_file("en")
    if not path.is_file():
        raise FileNotFoundError(f"no English Silero model at {path}; run install.sh (or set PAGEREADER_EN_MODEL)")
    t0 = time.time()
    m = load_silero(path)
    m.apply_tts(text="Ready.", speaker=EN_VOICE, sample_rate=SR)
    models["en"] = m
    log.info("silero v3_en loaded from %s in %.1fs (voice %s)", path, time.time() - t0, EN_VOICE)


def load_russian():
    """translit + accent (RUAccent) + Silero v5_ru; called only when paths.lang_status("ru") is satisfied."""
    global translit, accent
    t0 = time.time()
    d = paths.ru_text_dir()
    sys.path.insert(0, str(d))
    import accent as ac
    import translit as tr

    log.info("translit/accent from %s", d)
    path = paths.model_file("ru")
    m = load_silero(path)
    log.info("silero v5_ru loaded from %s in %.1fs", path, time.time() - t0)
    t1 = time.time()
    ac.load()
    log.info("ruaccent loaded in %.1fs", time.time() - t1)
    ac.accent("Проверка связи.")  # warm the omograph model once
    m.apply_tts(text="Проверка.", speaker=SPEAKER, sample_rate=SR, put_accent=True, put_yo=True)
    translit, accent, models["ru"] = tr, ac, m


LOADERS = {"ru": load_russian}  # a new optional language adds its loader here


# ---- HTTP ---------------------------------------------------------------------------------------
@contextlib.asynccontextmanager
async def lifespan(app):
    threading.Thread(target=load_models, daemon=True, name="loader").start()
    threading.Thread(target=worker, daemon=True, name="tts").start()
    yield


app = FastAPI(title="PageReader TTS", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=(
        r"^(chrome-extension://[a-p]{32}|moz-extension://[-0-9a-f]+|https?://(127\.0\.0\.1|localhost)(:\d+)?)$"
    ),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
    expose_headers=["X-Audio-Seconds", "X-Lang", "X-Voice"],
    max_age=3600,
)
LOCAL_HOST = re.compile(rf"(127\.0\.0\.1|localhost)(:{PORT})?", re.IGNORECASE)


@app.middleware("http")
async def only_local_host(request: Request, call_next):
    """403 unless the Host header names this server on loopback (see the module docstring: DNS rebinding).
    Added after CORS, so it runs first, preflight requests included."""
    if not LOCAL_HOST.fullmatch(request.headers.get("host", "")):
        return JSONResponse({"detail": "forbidden host"}, status_code=403)
    return await call_next(request)


class Prefetch(BaseModel):
    paragraphs: list[str]
    session: str = ""
    lang: str = "auto"  # auto | en | ru
    hint: str = ""  # the page's <html lang>, for paragraphs without letters
    voices: dict[str, str] = {}  # {"ru": "xenia", "en": "en_0"}; missing or unknown -> the default voice


class Synth(BaseModel):
    text: str
    lang: str = "auto"
    hint: str = ""
    voice: str = ""


def wait_ready():
    if load_error:
        raise HTTPException(503, f"models failed to load: {load_error}")
    if not ready.wait(timeout=180):
        raise HTTPException(503, load_error or "models are still loading")


@app.get("/health")
def health():
    with lock:
        langs = installed()
        return {
            "ok": True,
            "ready": ready.is_set(),
            "error": load_error or None,
            "queue": len(pending),
            "langs": langs,
            "unavailable": dict(unavailable),
            "speaker": SPEAKER if "ru" in langs else None,
            "en_voice": EN_VOICE if "en" in langs else None,
            "voices": voices() if ready.is_set() else {},
            "default_voices": {lang: DEFAULT_VOICE[lang] for lang in langs},
            "cached": sum(1 for j in jobs.values() if j.state == "done"),
            "sample_rate": SR,
        }


@app.post("/prefetch")
def prefetch(req: Prefetch):
    global current_session
    wait_ready()
    texts = [clean(p) for p in req.paragraphs]
    with lock:
        if req.session != current_session:  # a new page: forget what the old one still wanted
            current_session = req.session
            pending.clear()
    langs = [resolve(t, req.lang, req.hint) for t in texts]
    jobs_ = [enqueue(t, lang, req.voices.get(lang), queue=False) for t, lang in zip(texts, langs)]
    with lock:
        session_order[:] = [j.id for j in jobs_]
        session_index.clear()
        session_index.update({jid: i for i, jid in reversed(list(enumerate(session_order)))})  # first position wins
        want(0)
    return {
        "ids": [j.id for j in jobs_],
        "langs": [j.lang for j in jobs_],
        "voices": [j.voice for j in jobs_],
        "installed": installed(),
        "session": req.session,
    }


def finished(job):
    """(state, error, wav, seconds) of a job, read together under the lock."""
    with lock:
        return job.state, job.error, job.wav, job.seconds


def wav_response(job, wav, seconds, no_store=False):
    headers = {"Cache-Control": "no-store"} if no_store else {}
    headers.update({"X-Audio-Seconds": f"{seconds:.2f}", "X-Lang": job.lang, "X-Voice": job.voice})
    return Response(wav, media_type="audio/wav", headers=headers)


@app.get("/audio/{jid}")
def audio(jid: str, request: Request, wait: float = 120):
    wait_ready()
    with lock:
        job = jobs.get(jid)
        if job is None:
            raise HTTPException(404, "unknown id; call /prefetch first")
        touch(job)
        state, error = job.state, job.error
    if state == "unsupported":
        raise HTTPException(422, error)
    if state in ("pending", "error"):
        job = enqueue(job.text, job.lang, job.voice, front=True)
    with lock:
        if jid in session_index:  # the player moved on: keep the next AHEAD paragraphs coming
            want(session_index[jid])
    if not job.done.wait(timeout=wait):
        raise HTTPException(504, "synthesis timed out")
    state, error, wav, seconds = finished(job)
    if state == "error":
        raise HTTPException(500, error)
    return wav_response(job, wav, seconds, no_store=True)


@app.post("/synth")
def synth(req: Synth):
    wait_ready()
    text = clean(req.text)
    job = enqueue(text, resolve(text, req.lang, req.hint), req.voice or None, front=True)
    job.done.wait(timeout=120)
    state, error, wav, seconds = finished(job)
    if state == "unsupported":
        raise HTTPException(422, error)
    if state == "error":
        raise HTTPException(500, error)
    if state != "done":
        raise HTTPException(504, "synthesis timed out")
    return wav_response(job, wav, seconds)


@app.get("/", response_class=HTMLResponse)
def index():
    return (HERE / "test.html").read_text(encoding="utf-8")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
