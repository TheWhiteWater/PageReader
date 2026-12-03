# make install   -> sh install.sh (English; LANGS=ru adds Russian: make install LANGS=ru)
# make test      -> unit tests (pytest if installed, else the plain runner)
# make check     -> verify the models on disk, download nothing (LANGS=ru to include Russian)
# make package   -> dist/pagereader-<version>.zip of extension/ (manifest.json at the zip root)
PY ?= $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)
LANGS ?=
VERSION := $(shell python3 -c "import json; print(json.load(open('extension/manifest.json'))['version'])")

.PHONY: install test check package clean

install:
	sh install.sh $(foreach l,$(LANGS),--lang $(l))

test:
	$(PY) -m pytest -q tests 2>/dev/null || $(PY) tests/test_paths.py

check:
	$(PY) fetch_models.py --check $(LANGS)

package:
	mkdir -p dist
	rm -f dist/pagereader-$(VERSION).zip
	cd extension && zip -qr -X ../dist/pagereader-$(VERSION).zip . -x '*.DS_Store' -x '*~'
	@echo dist/pagereader-$(VERSION).zip

clean:
	rm -rf dist
