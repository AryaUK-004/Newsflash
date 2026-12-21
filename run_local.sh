#!/usr/bin/env bash
set -e
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
python -m spacy download en_core_web_sm || true
if [ ! -f ".env" ]; then
  cp .env.example .env
fi
python -m scripts.seed_db
pytest -v
uvicorn app.api.main:app --host 0.0.0.0 --port 8000 --reload
