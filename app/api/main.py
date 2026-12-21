from contextlib import asynccontextmanager
import os
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from app.api.routes_api import router as api_router
from app.api.routes_web import router as web_router
from app.config import get_settings
from app.db.session import init_db
from scripts.seed_db import ensure_seeded

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    ensure_seeded()
    os.makedirs(os.path.join(settings.data_dir, "audio"), exist_ok=True)
    yield


app = FastAPI(title="Newsflash Multimodal Agent", version="1.0.0", lifespan=lifespan)
os.makedirs(os.path.join(settings.data_dir, "audio"), exist_ok=True)
app.mount("/media/audio", StaticFiles(directory=os.path.join(settings.data_dir, "audio")), name="audio")
app.include_router(api_router, prefix="/api/v1")
app.include_router(web_router)
