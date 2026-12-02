#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
: "${LABOPS_MODEL_FILE:?Set LABOPS_MODEL_FILE to your local GGUF model file}"
LABOPS_LLAMA_SERVER="${LABOPS_LLAMA_SERVER:-llama-server}"
exec "$LABOPS_LLAMA_SERVER" --model "$LABOPS_MODEL_FILE" --host 127.0.0.1 --port 11435 --device none --n-gpu-layers 0 --no-kv-offload --ctx-size 8192 --threads 4 --no-webui --offline --jinja --alias labops-gemma
