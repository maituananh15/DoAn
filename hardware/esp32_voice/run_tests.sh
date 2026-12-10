#!/usr/bin/env bash
# Chạy toàn bộ unit test ở hai môi trường:
# - .venv (Python 3.14, có thư viện robot): bộ chính.
# - .runtime/rag-venv (Python 3.10, có torch/dotenv/fastembed): các test cần thư viện RAG.
set -uo pipefail
cd "$(dirname "$0")"
rc=0
echo '== .venv: bộ chính'
.venv/bin/python -m unittest discover -s tests -t . "$@" || rc=1
echo '== .runtime/rag-venv: test RAG'
.runtime/rag-venv/bin/python -m unittest tests.test_createdb_safety tests.test_rebuild_kb \
    tests.test_post_retrieval_scope tests.test_scope_fix tests.test_add_kb_source tests.test_rag_env tests.test_generation_prompt \
    tests.test_legal_calc_params tests.test_legal_calc_extract_sdk "$@" || rc=1
exit $rc
