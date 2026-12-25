#!/bin/sh
set -eu

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
build_context="$(mktemp -d "${TMPDIR:-/tmp}/maintidoc-kiri-build.XXXXXX")"
trap 'rm -rf -- "$build_context"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Limit the build context before Docker scans the workspace or transfers files.
mkdir -p "$build_context/.streamlit" "$build_context/config" "$build_context/docs"
cp Dockerfile .dockerignore app.py pyproject.toml uv.lock "$build_context/"
cp -R src prompts "$build_context/"
cp .streamlit/config.toml "$build_context/.streamlit/"
cp config/corpus.json config/model-lock.json config/phase2-model-lock.json \
    config/generation-models.json config/retention-policy.json "$build_context/config/"
cp docs/Manuel_Maintenance_SAN_Projet_Integrateur.pdf "$build_context/docs/"

docker --context kiri buildx build --builder "${MAINTIDOC_KIRI_BUILDER:-kiri}" \
    --load --tag maintidoc-san:phase7 "$build_context"
