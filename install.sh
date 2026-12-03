#!/bin/sh
# PageReader installer: a Python venv in .venv, the server's dependencies, the models, and the native
# messaging host for the extension's "Start server" button. Everything stays in this folder and in your
# home directory; nothing needs root. Safe to re-run: it skips what is already there, and a language
# installed earlier stays installed.
#
#   sh install.sh               # English (always installed)
#   sh install.sh --lang ru     # English plus Russian (another ~1.2 GB; see "Adding a second language")
#   sh install.sh --no-native   # do not register the native messaging host
#   sh install.sh --service     # also write ~/.config/systemd/user/pagereader.service (not enabled)
#   sh install.sh --dry-run ... # print what would be installed and stop
#
# Environment: PYTHON (interpreter for the venv, default python3), TORCH_INDEX (where torch comes from,
# default the PyTorch CPU index; set it empty to use PyPI).
set -eu

ROOT=$(cd "$(dirname "$0")" && pwd)
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
PYTHON=${PYTHON:-python3}
TORCH_INDEX=${TORCH_INDEX-https://download.pytorch.org/whl/cpu}
# Languages that can be added with --lang; must match OPTIONAL_LANGS in paths.py (a test checks it). Each one
# has a requirements-<lang>.txt and is understood by fetch_models.py.
OPTIONAL_LANGS="ru"
LANGS=""
NATIVE=1
SERVICE=0
DRY=0

usage_error() { echo "$1 (see sh install.sh --help)" >&2; exit 2; }
add_lang() {
  case " $OPTIONAL_LANGS " in
    *" $1 "*) case " $LANGS " in *" $1 "*) ;; *) LANGS="${LANGS:+$LANGS }$1" ;; esac ;;
    *) usage_error "unknown language: $1 (available: $OPTIONAL_LANGS; English is always installed)" ;;
  esac
}

while [ $# -gt 0 ]; do
  case "$1" in
    --lang) [ $# -ge 2 ] || usage_error "--lang needs a language, e.g. --lang ru"; add_lang "$2"; shift ;;
    --lang=*) add_lang "${1#--lang=}" ;;
    --no-native) NATIVE=0 ;;
    --service) SERVICE=1 ;;
    --dry-run) DRY=1 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) usage_error "unknown option: $1" ;;
  esac
  shift
done

REQS="requirements.txt"
for l in $LANGS; do REQS="$REQS requirements-$l.txt"; done

if [ "$DRY" = 1 ]; then
  echo "venv: $VENV"
  echo "languages: en${LANGS:+ $LANGS}"
  echo "requirements: $REQS"
  echo "native host: $([ "$NATIVE" = 1 ] && echo yes || echo no)"
  echo "systemd unit: $([ "$SERVICE" = 1 ] && echo yes || echo no)"
  exit 0
fi

step() { printf '\n== %s\n' "$*"; }

step "Python"
command -v "$PYTHON" >/dev/null 2>&1 || { echo "no $PYTHON on PATH; install Python 3.11 or newer" >&2; exit 1; }
"$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || {
  echo "$("$PYTHON" -V 2>&1) is too old: PageReader needs Python 3.11 or newer (set PYTHON=python3.12 etc.)" >&2; exit 1; }
"$PYTHON" -c 'import venv, ensurepip' 2>/dev/null || {
  echo "$PYTHON has no venv/ensurepip module (Debian/Ubuntu: install the python3-venv package)" >&2; exit 1; }
if [ ! -x "$PY" ]; then
  "$PYTHON" -m venv "$VENV"
  echo "created $VENV"
else
  echo "using $VENV"
fi
"$PY" -m pip install --quiet --upgrade pip

step "Dependencies"
if ! "$PY" -c 'import torch' 2>/dev/null; then
  if [ -n "$TORCH_INDEX" ]; then
    "$PY" -m pip install torch --index-url "$TORCH_INDEX"
  else
    "$PY" -m pip install torch
  fi
fi
for r in $REQS; do
  "$PY" -m pip install -r "$ROOT/$r"
done

step "Models"
# shellcheck disable=SC2086  # LANGS is a space-separated list of language codes
(cd "$ROOT" && "$PY" fetch_models.py $LANGS)

if [ "$NATIVE" = 1 ]; then
  step "Native messaging host (the popup's Start server button)"
  sh "$ROOT/native/install.sh"
fi

if [ "$SERVICE" = 1 ]; then
  step "systemd user unit"
  UNIT_DIR="$HOME/.config/systemd/user"
  mkdir -p "$UNIT_DIR"
  # the server's Python: PAGEREADER_PYTHON from the environment or pagereader.env, else .venv
  SERVER_PY=$(cd "$ROOT" && "$PY" -c 'import sys; sys.path.insert(0, "native"); import pagereader_host as h; print(h.python_for(h.settings()))')
  esc() { printf '%s' "$1" | sed 's/[\\|&]/\\&/g'; }
  sed -e "s|@ROOT@|$(esc "$ROOT")|g" -e "s|@PYTHON@|$(esc "$SERVER_PY")|g" "$ROOT/pagereader.service" > "$UNIT_DIR/pagereader.service"
  echo "wrote $UNIT_DIR/pagereader.service; enable it with:"
  echo "  systemctl --user daemon-reload && systemctl --user enable --now pagereader"
fi

step "Done"
INSTALLED=$(cd "$ROOT" && "$PY" -c 'import paths; print(" ".join(paths.available_langs()))')
cat <<EOF
Start the server:      $PY $ROOT/server.py
Then in Chrome:        chrome://extensions -> Developer mode -> Load unpacked -> $ROOT/extension
After loading it, the popup's "Start server" button can launch the server for you.
Languages installed:   $INSTALLED
EOF
case " $INSTALLED " in *" ru "*) ;; *) echo "Add Russian later with: sh install.sh --lang ru" ;; esac
