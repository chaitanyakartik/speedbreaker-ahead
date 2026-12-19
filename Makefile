# Speed-Breaker Ahead: one entry point (STACK-LOCAL §9.3). Portable make (works with macOS's make 3.81).
# Everything here runs with no network beyond setup, and with no AWS, unless the target says "AWS".
SHELL := /bin/bash
# .env is read by sba/config.py (Python) and vite.config.ts (web); make only needs three values from it.
envval = $(shell test -f .env && grep -E '^$(1)=' .env | tail -1 | sed -e 's/^[^=]*=//' -e 's/[[:space:]]*\#.*$$//' -e 's/[[:space:]]*$$//')
PY      := uv run --python 3.12
SBA     := $(PY) python -m
PORT_API := $(or $(call envval,SBA_PORT_API),8731)
PORT_WEB := $(or $(call envval,SBA_PORT_WEB),8732)
SBA_NGROK_DOMAIN := $(or $(SBA_NGROK_DOMAIN),$(call envval,SBA_NGROK_DOMAIN))
SBA_DATA_DIR ?= $(or $(call envval,SBA_DATA_DIR),./.sba-data)

.PHONY: help setup dev api web tunnel preview web-build test test-py test-web e2e prove prove-sim process rebuild \
        import-drive import-sensorlogger synth freeze-params bundle gen-audio clips-local freeze-fixture sync label tune smoke-aws outputs-env push-drives parity publish-static voice-aws web-deploy secrets-scan clips-polly synth-cdk bundle clean-data

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/' | sort

setup: ## Toolchain and dependencies (uv + Python 3.12, npm ci in web/)
	uv python install 3.12
	uv sync --extra api --extra eval --extra aws
	cd web && npm ci
	@command -v ngrok >/dev/null || echo "NOTE: ngrok not found (brew install ngrok) - needed only to open the app on the phone"
	@test -f .env || echo "NOTE: cp .env.example .env and fill SBA_PORT_API, SBA_PORT_WEB, SBA_NGROK_DOMAIN, SBA_WRITE_PASSCODE"

api: ## Local API (FastAPI) on $SBA_PORT_API
	$(PY) uvicorn sba.api.local_server:app --host 0.0.0.0 --port $(PORT_API)

web: ## Vite dev server on $SBA_PORT_WEB (proxies /v1, /packs, /voice to the API); laptop only
	cd web && npx vite --port $(PORT_WEB)

dev: ## API + Vite dev together (Ctrl-C stops both)
	@trap 'kill 0' INT TERM; $(MAKE) api & $(MAKE) web & wait

web-build: ## Build the PWA into web/dist
	cd web && npm run build

preview: web-build ## The BUILT app + API: the only thing the phone loads (run `make tunnel` in a second terminal)
	@trap 'kill 0' INT TERM; $(MAKE) api & (cd web && npx vite preview --port $(PORT_WEB)) & wait

tunnel: ## ngrok on the stable dev domain -> the web port
	@test -n "$(SBA_NGROK_DOMAIN)" || (echo "set SBA_NGROK_DOMAIN in .env" && exit 1)
	ngrok http --url=$(SBA_NGROK_DOMAIN) $(PORT_WEB)

test: test-py test-web ## All unit + contract tests (no network, no AWS)

test-py:
	$(PY) pytest tests

test-web:
	cd web && npx vitest run

e2e: ## A SIMULATED drive through import -> detect -> merge -> publish
	$(PY) pytest tests/e2e -q

prove: ## The proof on REAL labelled test drives only (SPEC §13.6); refuses simulated drives
	$(SBA) sba.eval.prove $(if $(DRIVE),--drive $(DRIVE),)

prove-sim: ## Synthetic plumbing check, labelled SIMULATED, never quoted as accuracy -> results/prove-sim/
	$(SBA) sba.eval.prove_sim

process: ## Run the pipeline for one imported drive: make process DRIVE=<drive_id>
	@test -n "$(DRIVE)" || (echo "usage: make process DRIVE=<drive_id>" && exit 1)
	$(SBA) sba.pipeline.cli process $(DRIVE)

rebuild: ## Deterministic rebuild of hazards, passes and pack (make rebuild UPTO=<drive_id> to stop early)
	$(SBA) sba.pipeline.cli rebuild $(if $(UPTO),--upto $(UPTO),)

import-drive: ## Ingest a phone export: make import-drive ZIP=path/to/<id>.sba.zip
	@test -n "$(ZIP)" || (echo "usage: make import-drive ZIP=<file.sba.zip>" && exit 1)
	$(PY) python tools/import_drive.py "$(ZIP)"

import-sensorlogger: ## Convert a Sensor Logger export: make import-sensorlogger ZIP=path/to/export.zip
	@test -n "$(ZIP)" || (echo "usage: make import-sensorlogger ZIP=<export.zip>" && exit 1)
	$(PY) python tools/import_sensorlogger.py "$(ZIP)"

synth: ## Write a SIMULATED drive into the local store (refused by `make prove`)
	$(PY) python tools/synth_drive.py

secrets-scan: ## gitleaks over the tree and the whole history
	@command -v gitleaks >/dev/null || (echo "install gitleaks: brew install gitleaks" && exit 1)
	gitleaks detect --source . --config .gitleaks.toml --redact --verbose

clips-polly: ## AWS (owner runs): the 53 English clips with Amazon Polly, profile winterhacks
	AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 $(PY) --with boto3 python tools/clips_polly.py

bundle: ## Lambda zip contents in build/lambda: numpy + scipy for arm64 py3.12, plus sba/ (AWS-MIGRATION §3.3)
	rm -rf build/lambda && mkdir -p build/lambda
	uv pip install --quiet --python-platform aarch64-manylinux2014 --python-version 3.12 --only-binary=:all: \
	  --target build/lambda numpy scipy
	cp -R sba build/lambda/sba
	rm -rf build/lambda/sba/api/local_server.py build/lambda/sba/eval build/lambda/sba/sim/synth_drive.py
	find build/lambda -name __pycache__ -type d -prune -exec rm -rf {} +
	@du -sh build/lambda | sed 's/^/unzipped bundle size: /'

freeze-params: ## Write sba/params/frozen.json + print its hash and the LEARNINGS line: [PARAMS=tuned.json] [VERSION=p2-frozen] [FORCE=1]
	$(PY) python tools/freeze_params.py $(PARAMS) $(if $(VERSION),--version $(VERSION),) $(if $(FORCE),--force,)

freeze-fixture: ## Crop an imported REAL drive to data/route/route_polygon.geojson into data/drives/<id>/: make freeze-fixture DRIVE=<id> [FORCE=1]
	@test -n "$(DRIVE)" || (echo "usage: make freeze-fixture DRIVE=<drive_id>" && exit 1)
	$(PY) python tools/freeze_fixture.py $(DRIVE) $(if $(FORCE),--force,)

sync: ## Sync a drive to its dashcam video: make sync DRIVE=<id> VIDEO=<file.mp4|.wav> [TAP=<video s of first tap>] | MANUAL=<offset_s>
	@test -n "$(DRIVE)" || (echo "usage: make sync DRIVE=<id> VIDEO=<file> | MANUAL=<offset_s>" && exit 1)
	$(PY) python tools/sync_drive.py $(DRIVE) $(if $(MANUAL),--manual $(MANUAL),"$(VIDEO)") $(if $(TAP),--tap-video-s $(TAP),)

label: ## The blind label page URL for a drive (needs `make dev` or `make preview` running)
	@echo "label page: http://localhost:$(PORT_WEB)/label$(if $(DRIVE),?drive=$(DRIVE),)   (needs make dev running)"

tune: ## Grid-search detector DEFAULTs on the DEV drives in data/split.json only; never writes params: [GRID=grid.json] [OUT=report.json] [DRIVE=<id>]
	$(PY) python tools/tune.py $(if $(GRID),--grid $(GRID),) $(if $(OUT),--out $(OUT),) $(if $(DRIVE),--drive $(DRIVE),)

gen-audio: ## Synthesise web/public/audio/{beep,tick,chime}.wav (deterministic; made by us)
	$(PY) python tools/gen_audio.py

clips-local: ## macOS only, fallback if Polly is blocked: 53 English clips with `say` (Rishi) -> .m4a + manifest
	$(PY) python tools/clips_local.py

AWS := AWS_PROFILE=winterhacks AWS_REGION=ap-south-1
smoke-aws: ## AWS (owner, read-only): checks -> redacted docs/evidence/smoke-aws-*.json  [FN=<ScipySmokeFunction>]
	$(AWS) $(PY) --extra aws python tools/smoke_aws.py $(if $(FN),--function $(FN),)

outputs-env: ## AWS (owner): stack outputs -> .env.aws (gitignored)
	$(AWS) $(PY) --extra aws python tools/outputs_to_env.py > .env.aws.tmp && mv .env.aws.tmp .env.aws

push-drives: ## AWS (owner): re-upload local drives through the deployed API, in started_at order [ONLY=<id>]
	$(AWS) $(PY) --extra aws python tools/push_drives.py $(if $(ONLY),--only $(ONLY),)

parity: ## AWS (owner): MODE=incremental (comparison 1) | stores (comparison 2, default)
	$(AWS) $(PY) --extra aws python tools/parity.py --mode $(or $(MODE),stores)

publish-static: ## Replay bundles + EVAL#latest through the ports; ENV=aws also invalidates /replay/*
	$(if $(filter aws,$(ENV)),$(AWS) ,)$(PY) --extra aws python tools/publish_static.py --target $(or $(ENV),local)

voice-aws: ## AWS (owner): upload voice/ clips + manifest to the public bucket
	$(AWS) $(PY) --extra aws python tools/voice_aws.py

web-deploy: ## AWS (owner): sync web/dist to s3://<public>/app/ (--delete scoped to app/) + invalidate /index.html /sw.js
	$(AWS) bash tools/web_deploy.sh

synth-cdk: bundle ## `cdk synth` only. Never deploys. Needs no AWS credentials.
	cd infra && npm ci --silent && npx cdk synth --quiet

clean-data: ## Delete the local store (.sba-data/). Asks first.
	@read -p "Delete $(SBA_DATA_DIR)? [y/N] " a && [ "$$a" = y ] && rm -rf $(SBA_DATA_DIR)
