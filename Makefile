-include .env
export

COMPOSE ?= podman compose
IMAGE ?= ghcr.io/jaedync/crucible-strix-halo:v0.62.0

.PHONY: init pull update download-check download download-verify download-ablate \
        up down restart stop start logs logs-crucible logs-webui status health models bench chat help

init:
	@test -f .env || cp .env.example .env
	@mkdir -p "$${CRUCIBLE_CACHE_DIR_HOST:-./cache}"
	@mkdir -p "$${CRUCIBLE_MODELS_DIR:-/home/byspy/bosgame-ai/models/crucible}"
	@echo "Configurazione pronta (.env)."

pull:
	podman pull "$(IMAGE)"

update: pull
	$(COMPOSE) up -d

download-check: init
	@python3 tools/download.py --dry-run

download: init
	@python3 tools/download.py

download-verify: init
	@python3 tools/download.py --verify-only

download-ablate: init
	@python3 tools/download.py --ablate-only

up: init
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

restart:
	$(COMPOSE) restart

stop:
	$(COMPOSE) stop

start:
	$(COMPOSE) start

logs:
	$(COMPOSE) logs -f --tail=200

logs-crucible:
	$(COMPOSE) logs -f --tail=200 crucible

logs-webui:
	$(COMPOSE) logs -f --tail=200 webui

status:
	$(COMPOSE) ps

health:
	@curl --fail --silent --show-error http://127.0.0.1:$${CRUCIBLE_API_PORT:-8732}/health | jq . 2>/dev/null || curl --fail --silent --show-error http://127.0.0.1:$${CRUCIBLE_API_PORT:-8732}/health
	@echo

models:
	@curl --fail --silent --show-error http://127.0.0.1:$${CRUCIBLE_API_PORT:-8732}/v1/models | jq . 2>/dev/null || curl --fail --silent --show-error http://127.0.0.1:$${CRUCIBLE_API_PORT:-8732}/v1/models
	@echo

bench:
	@python3 tools/bench.py --url "http://127.0.0.1:$${CRUCIBLE_API_PORT:-8732}" --model "$${CRUCIBLE_MODEL_ID:-Mistral-5-Nano}" $(ARGS)

chat:
	@python3 tools/chat.py

help:
	@echo "Comandi disponibili (Mistral 5 Nano — Crucible v0.62.0):"
	@echo "  make init             - Crea .env da .env.example e prepara le cartelle"
	@echo "  make download-check   - Dry-run elenco file HF (~59 GB) usando HF_TOKEN_FILE"
	@echo "  make download         - Scarica i pesi via IPv4 con resume e verifica SHA-256"
	@echo "  make download-verify  - Verifica integrità SHA-256 dei file locali"
	@echo "  make download-ablate  - Scarica il sidecar opzionale abliteration (~1 MB)"
	@echo "  make up / down        - Avvia o ferma lo stack (porte 8732 API / 3006 WebUI)"
	@echo "  make pull / update    - Aggiorna immagine ufficiale Crucible e riavvia"
	@echo "  make status / health  - Stato container ed endpoint /health"
	@echo "  make models           - Mostra modelli e capacità su /v1/models"
	@echo "  make bench            - Benchmark Cold/Warm Prefill + Decode"
	@echo "  make chat             - Chat CLI interattiva con Prefill/Decode live"
