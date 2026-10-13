#!/usr/bin/env bash
set -e

export RAG_SYSTEM_PATH="${RAG_SYSTEM_PATH:-$(cd "$(dirname "$0")/../rag_system" && pwd)}"
export WEB_HOST="${WEB_HOST:-0.0.0.0}"
export WEB_PORT="${WEB_PORT:-5000}"

python app.py
