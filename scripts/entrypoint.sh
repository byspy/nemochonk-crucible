#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

MODEL_DIR="/models/nemochonk-preview"
OVERLAY_DIR="/models/crucible-overlays"

if [ ! -f "${MODEL_DIR}/params.json" ]; then
    echo "==========================================================================" >&2
    echo "ERRORE: Pesi base non trovati in ${MODEL_DIR}" >&2
    echo "Esegui prima: make download" >&2
    echo "==========================================================================" >&2
    exit 1
fi

ARGS=(
    serve "${MODEL_DIR}"
    --host 0.0.0.0
    --port "${CRUCIBLE_API_PORT:-8732}"
    --model-id "${CRUCIBLE_MODEL_ID:-Mistral-5-Nano}"
    --ctx "${CRUCIBLE_CTX:-262144}"
    --streams "${CRUCIBLE_SLOTS:-2}"
    --lookup "${CRUCIBLE_LOOKUP:-7}"
    --state-dir /cache
    --state-disk-gib "${CRUCIBLE_STATE_DISK_GIB:-64}"
    --conversation-cache-mib "${CRUCIBLE_CONVERSATION_CACHE_MIB:-4096}"
    --default-thinking "${CRUCIBLE_DEFAULT_THINKING:-on}"
    --temperature "${CRUCIBLE_TEMPERATURE:-1.0}"
    --top-p "${CRUCIBLE_TOP_P:-1.0}"
    --top-k "${CRUCIBLE_TOP_K:-0}"
    --min-p "${CRUCIBLE_MIN_P:-0.005}"
    --no-update-check
)

if [ "${CRUCIBLE_VISION:-1}" = "1" ]; then
    ARGS+=(--vision)
    VISION_DESC="Pixtral BF16 (attiva)"
else
    ARGS+=(--no-vision)
    VISION_DESC="disabilitata"
fi

DRAFT_DESC="default"
if [ -n "${CRUCIBLE_DRAFT_OVERLAY:-}" ] && [ "${CRUCIBLE_DRAFT_OVERLAY}" != "none" ]; then
    DRAFT_PATH="${OVERLAY_DIR}/${CRUCIBLE_DRAFT_OVERLAY}"
    if [ ! -f "${DRAFT_PATH}" ]; then
        echo "ERRORE: Draft overlay non trovato: ${DRAFT_PATH}" >&2
        echo "Esegui prima: make download" >&2
        exit 1
    fi
    ARGS+=(--draft-overlay "${DRAFT_PATH}")
    if [ -n "${CRUCIBLE_DRAFT_OVERLAY_SHA256:-}" ]; then
        ARGS+=(--draft-overlay-sha256 "${CRUCIBLE_DRAFT_OVERLAY_SHA256}")
    fi
    DRAFT_DESC="${CRUCIBLE_DRAFT_OVERLAY} (s125 depth-5)"
fi

if [ -n "${CRUCIBLE_ABLATE:-}" ]; then
    ABLATE_PATH="/models/${CRUCIBLE_ABLATE}"
    if [ ! -f "${ABLATE_PATH}" ]; then
        echo "ERRORE: Sidecar abliteration non trovato: ${ABLATE_PATH}" >&2
        echo "Scaricalo con: make download-ablate" >&2
        exit 1
    fi
    ARGS+=(--ablate "${ABLATE_PATH}" --ablate-mode "${CRUCIBLE_ABLATE_MODE:-request}")
    ABLATE_DESC="${CRUCIBLE_ABLATE} (mode=${CRUCIBLE_ABLATE_MODE:-request})"
else
    ABLATE_DESC="disabilitata (stock)"
fi

if [ -n "${CRUCIBLE_EXTRA_ARGS:-}" ]; then
    read -ra EXTRA_ARR <<< "${CRUCIBLE_EXTRA_ARGS}"
    ARGS+=("${EXTRA_ARR[@]}")
fi

mkdir -p /cache

echo "=========================================================================="
echo " Mistral 5 Nano (NemoChonk-95B) — Crucible Ufficiale v0.60.0 (gfx1151)"
echo " Modello       : ${MODEL_DIR} (id=${CRUCIBLE_MODEL_ID:-Mistral-5-Nano})"
echo " Vision        : ${VISION_DESC}"
echo " Contesto/Slot : ctx=${CRUCIBLE_CTX:-262144} | streams=${CRUCIBLE_SLOTS:-2} | lookup=${CRUCIBLE_LOOKUP:-7}"
echo " Drafter       : ${DRAFT_DESC}"
echo " Abliteration  : ${ABLATE_DESC}"
echo " Cache/Spill   : RAM=${CRUCIBLE_CONVERSATION_CACHE_MIB:-4096} MiB | Disk=/cache (${CRUCIBLE_STATE_DISK_GIB:-64} GiB)"
echo " Sampling      : T=${CRUCIBLE_TEMPERATURE:-1.0} | top_p=${CRUCIBLE_TOP_P:-1.0} | top_k=${CRUCIBLE_TOP_K:-0} | min_p=${CRUCIBLE_MIN_P:-0.005}"
echo "=========================================================================="

unset CRUCIBLE_ABLATE CRUCIBLE_ABLATE_MODE
exec /opt/crucible/bin/crucible "${ARGS[@]}"
