@echo off
if not exist .venv (
  python -m venv .venv
)
call .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
python -m spacy download en_core_web_sm
if not exist .env (
  copy .env.example .env
)
python -m scripts.seed_db
pytest -v
echo Starting Newsflash FastAPI server on http://localhost:8000 ...
uvicorn app.api.main:app --host 0.0.0.0 --port 8000 --reload
