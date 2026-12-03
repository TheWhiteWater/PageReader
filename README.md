# PageReader

A Chrome extension that reads the open web page aloud. Speech is synthesised by a small server running on your own
machine with [Silero](https://github.com/snakers4/silero-models) text-to-speech models: no cloud, no account, no text
leaves your computer.

<img src="docs/popup.png" width="320" alt="The PageReader popup while reading a page">

- Reads English out of the box. Russian can be added as a second language with one command
  ([Adding a second language](#adding-a-second-language)); then each paragraph is read in its own language.
- The article is extracted with Mozilla Readability; code blocks and terminal output are skipped.
- The current paragraph is highlighted and scrolled into view; Alt+click a paragraph to start there.
- Speed and voice are remembered per language. Audio keeps playing with the popup closed.

[README на русском](README.ru.md)

## Requirements

- **Linux** (tested on a Debian-based x86_64 distribution). The server itself is plain Python and may work elsewhere,
  but the installer and the "Start server" button are written for Linux.
- **Google Chrome or Chromium.**
- **Python 3.11 or newer** with the `venv` module (Debian/Ubuntu: `sudo apt install python3-venv`).
- **Disk: about 1 GB** in the project folder: the Python environment with CPU-only PyTorch (about 0.9 GB) and the
  English Silero model (57 MB). pip's download cache needs some more space during installation.
- **RAM: about 0.8 GB** for the running server (measured 0.77 GB resident with the English model loaded).
- **CPU only**, no GPU needed. On a desktop CPU a paragraph is synthesised several times faster than it is spoken.
- Internet access during installation only.

## Install

```bash
git clone https://github.com/TheWhiteWater/PageReader.git
cd PageReader
sh install.sh
```

`install.sh` creates `.venv` inside the folder, installs the CPU build of PyTorch (from
`https://download.pytorch.org/whl/cpu`) and the packages in `requirements.txt`, downloads the English model (see
[Models and licenses](#models-and-licenses)) and registers the native messaging host for the popup's "Start server"
button. It needs no root and is safe to re-run. Options: `--lang ru` (add Russian), `--no-native`, `--service` (see
below), `--dry-run` (print what would be installed). If your default `python3` is older than 3.11, run
`PYTHON=python3.12 sh install.sh`.

Prefer to do it by hand?

```bash
python3 -m venv .venv
.venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv/bin/pip install -r requirements.txt
.venv/bin/python fetch_models.py
sh native/install.sh
```

## Load the extension

1. Open `chrome://extensions`.
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and pick the `extension` folder inside PageReader.
4. Pin the PageReader icon: the puzzle piece right of the address bar, then the pin.
5. Open an article, click the icon, then the big play button.

The extension ID of an unpacked extension is derived from its folder path, and the native messaging host is
registered for that ID. If you move the folder, run `sh native/install.sh` again and reload the extension.

The extension's interface follows the browser's language: English by default, Russian in a Russian-language Chrome.

## Start the server

```bash
.venv/bin/python server.py
```

The server listens on `127.0.0.1:3610` only. The English model loads in a couple of seconds (Russian adds about ten);
until then `/health` reports `"ready": false` and the popup says the models are loading. You can also try it without
the extension: open http://127.0.0.1:3610/ and paste some text.

**Start server button.** When the server is not running, the popup shows a **Start server** button. An extension
cannot start programs, so the button asks a tiny native messaging host (`native/pagereader_host.py`), which Chrome
allows only this extension to call. It does one thing: if nothing listens on the port, it starts `server.py` in the
background with `.venv/bin/python`, logging to `logs/server.log`.

**As a systemd user service** (optional):

```bash
sh install.sh --service
systemctl --user daemon-reload && systemctl --user enable --now pagereader
journalctl --user -u pagereader -f
```

## Use it

| Action | How |
| --- | --- |
| Open the panel | **Alt+Shift+P** or the toolbar icon |
| Read / pause | **Alt+Shift+R**, or Space in the panel |
| Read the selected text | **Alt+Shift+S**, or the right-click menu |
| Previous / next paragraph | ← / → in the panel |
| Start from a paragraph | Alt+click it on the page |

Change the shortcuts at `chrome://extensions/shortcuts`. The panel also has speed (0.7× to 2×, remembered per
language), volume and a voice picker (`en_0` to `en_117` for English). If reading is started from a shortcut while
the server is down, a red "!" appears on the toolbar icon.

English speech has numbers spelled out first (years read as years). Text in a language the server does not have is
skipped, and the panel says so: with only English installed, Russian paragraphs of a page are skipped with a note,
and a page that is entirely Russian shows "This text is in Russian, which is not installed on the server".

## Adding a second language

Russian is the second language PageReader supports. In the PageReader folder:

```bash
sh install.sh --lang ru
```

That installs `requirements-ru.txt` (RUAccent with its ONNX runtime and tokenizers, and SciPy for the Russian model)
and downloads the Russian Silero model and RUAccent's dictionaries and models. Restart the server: `/health` then
lists `"langs": ["en", "ru"]` and the panel gains a language switch (**Auto / EN / RU**) and a Russian voice picker
(`xenia` by default, also `baya`, `kseniya`, `aidar`, `eugene`).

**What it adds:** about 1.2 GB of disk (Russian Silero model 145 MB, RUAccent data about 700 MB, Python packages
about 330 MB) and about 2.7 GB of RAM (measured: 0.77 GB resident English only, 3.5 GB with Russian), plus about
ten seconds of start-up.

**How Russian is read.** Each paragraph gets a language: in **Auto**, more Latin than Cyrillic letters means English,
otherwise Russian; a paragraph without letters takes the page's `<html lang>`. A block holding both an English
original and its Russian translation (at least 40 letters of each script) is split by sentence and read with both
voices. A Russian paragraph then goes through a stress pipeline before Silero speaks it:

1. `ru/translit.py` rewrites Latin words and digits in Cyrillic as they are pronounced (brand names, acronyms letter
   by letter, numbers and years in the right case) and applies a dictionary of word stress for names;
2. `ru/accent.py` runs [RUAccent](https://github.com/Den4ikAI/ruaccent), which places stress and «ё» from context
   (homographs included);
3. Silero `v5_ru` speaks the marked-up text at 48 kHz. English speech is levelled to the Russian voice (about
   −19 dBFS, peaks under −1 dBFS), so a mixed page does not jump in volume.

**Licenses:** the Russian Silero model is CC BY-NC 4.0 like the English one, and RUAccent's package ships a
CC BY-NC-ND 4.0 license file: both non-commercial (see [Models and licenses](#models-and-licenses)).

**Other languages.** Silero also publishes TTS models for German (`de`), Spanish (`es`), French (`fr`), Ukrainian
(`ua`), Uzbek (`uz`), Tatar (`tt`), Bashkir (`ba`), Kalmyk (`xal`), a set of Indic languages (`indic`), and
multi-language CIS, Turkic and Caucasian packages. None of them is wired up in PageReader: each would need a code
change (its model in `paths.py`, a `requirements-<lang>.txt`, a synthesis function in `server.py`, language
detection and panel controls in the extension). There is no Chinese, Japanese or Korean.

## Configuration

Environment variables of `server.py`. For the Start server button and the systemd unit, put them in
`pagereader.env` in the project folder (copy `pagereader.env.example`): Chrome starts the native host with the
desktop session's environment, so a file is the reliable place.

| Variable | Default | What |
| --- | --- | --- |
| `PAGEREADER_PORT` | `3610` | Port. For another port, point the extension at it: on `chrome://extensions` open the service worker's console and run `chrome.storage.local.set({ server: 'http://127.0.0.1:3611' })`. |
| `PAGEREADER_EN_VOICE` | `en_0` | Default English voice |
| `PAGEREADER_SPEAKER` | `xenia` | Default Russian voice |
| `PAGEREADER_EN_TARGET_DB` | `-19` | English speech level, dBFS |
| `PAGEREADER_THREADS` | `8` | CPU threads for synthesis |
| `PAGEREADER_AHEAD` | `4` | Paragraphs synthesised ahead of the one playing |
| `PAGEREADER_MODELS` | `models/` | Folder with `v3_en.pt` (and `v5_ru.pt`) |
| `PAGEREADER_EN_MODEL`, `PAGEREADER_RU_MODEL` | | One model file each, overriding the folder |
| `PAGEREADER_PYTHON` | `.venv/bin/python` | Python the Start server button runs `server.py` with |
| `PAGEREADER_RU_DIR` | | Advanced: a folder with your own `translit.py` and `accent.py` to use instead of the bundled `ru/` |

Model files are looked up in this order: `PAGEREADER_EN_MODEL` / `PAGEREADER_RU_MODEL`, then the models folder,
then the cache folder of an installed `silero` pip package (`site-packages/silero/model/`). The server never
downloads them; `fetch_models.py` does (`fetch_models.py ru` for Russian), and `fetch_models.py --check [ru]`
verifies what is on disk.

## Server API

| Request | What it does |
| --- | --- |
| `GET /health` | `{"ok", "ready", "error", "langs", "unavailable", "voices", "default_voices", "queue", "cached"}`; `langs` lists the installed languages, `unavailable` says what is missing for the others |
| `POST /prefetch` `{"paragraphs": [...], "session": "...", "lang": "auto", "hint": "en-US", "voices": {"en": "en_0"}}` | Registers a page's paragraphs in reading order; returns `{"ids", "langs", "voices", "installed"}`. A new session drops the previous page's queue. |
| `GET /audio/{id}` | The paragraph's WAV; waits for synthesis and moves it to the front of the queue on a skip. `422` with `{"detail": "Russian is not installed on this server: ..."}` for a paragraph in a language that is not installed. |
| `POST /synth` `{"text": "...", "lang": "auto", "voice": "en_3"}` | One paragraph straight to WAV (same `422`). |

The server synthesises only a few paragraphs ahead of the one being played, so the CPU works in short bursts.
Finished paragraphs stay in an in-memory cache (up to 400 MB), so re-reading a page is instant. Paragraphs longer
than 700 characters are cut at sentence ends. CORS is open only to `chrome-extension://`, `moz-extension://` and
localhost origins.

## Measurements

Desktop CPU, 4 to 8 threads:

| Check | Result |
| --- | --- |
| English paragraph, 110 characters (4 threads) | 0.9 to 1.1 s of synthesis for 8.0 s of speech |
| Russian paragraph, 123 characters (4 threads) | 0.3 s for 8.2 s of speech |
| 50-paragraph Russian article: first sound after the request | 0.21 s |
| Replaying a cached paragraph | under 1 ms |

## Models and licenses

The PageReader code is under the [MIT license](LICENSE). The models are **not** part of this repository and are not
covered by it: `install.sh` downloads them from their authors, and their licenses apply to you.

- **Silero TTS models** (`v3_en.pt`, and `v5_ru.pt` for Russian) are published by Silero under
  [CC BY-NC 4.0](https://github.com/snakers4/silero-models/blob/master/LICENSE): **non-commercial use only**.
  They are downloaded from `models.silero.ai` into `models/` and checked against the SHA-256 of the files PageReader
  was tested with.
- **RUAccent** (Russian only: the `ruaccent` package and its dictionaries and ONNX models, downloaded from the
  Hugging Face repo `ruaccent/accentuator` at a pinned commit). Its PyPI metadata lists an Apache classifier, but the
  `LICENSE` file shipped in the package is **CC BY-NC-ND 4.0**, and its README asks commercial users to contact the
  author. Treat it as non-commercial.
- **Mozilla Readability** 0.6.0 (`extension/vendor/`), Apache-2.0, unmodified.

So PageReader as installed is for personal, non-commercial use. Using it commercially would need other licenses for
the models, or another TTS engine.

## Development

```bash
make test             # unit tests
make check            # verify the models on disk (LANGS=ru to include Russian); downloads nothing
make package          # dist/pagereader-<version>.zip of the extension, manifest at the zip root
```

The popup can be previewed without Chrome with a mocked state: serve the folder (`cd extension && python3 -m
http.server`) and open `popup.html?demo=playing` (also `idle`, `down`, `skipping`, `done`; add `&lang=ru` for the
Russian strings). Interface strings live in `extension/_locales/<lang>/messages.json`.

```
server.py            FastAPI server: language detection, queue, cache, synthesis
paths.py             where models and the Russian pipeline are found; which languages are installed
fetch_models.py      model downloader and checker (used by install.sh)
ru/                  Russian text pipeline: translit.py (Latin and digits to Cyrillic, name stress), accent.py (RUAccent)
native/              native messaging host for the Start server button, and its installer
extension/           the Manifest V3 extension
  background.js      service worker, holds the reading state
  content.js         Readability, paragraphs, highlighting
  lang.js            splits mixed-script blocks by language
  offscreen.js       the single Audio element
  popup.*            the control panel
  _locales/          interface strings (en, ru)
tests/               unit tests
```
