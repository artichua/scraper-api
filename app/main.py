from contextlib import asynccontextmanager
from app.utils.browser import cerrar_navegador
from fastapi import FastAPI, Depends
from fastapi.middleware.gzip import GZipMiddleware
from app.core.access import acceso
from fastapi.middleware.cors import CORSMiddleware
from app.api.endpoints import router
import logging
import os

# Configuración central del logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("scraper-inteligente")

@asynccontextmanager
async def lifespan(app):
    try:
        yield
    finally:
        cerrar_navegador()


app = FastAPI(title="AI Scraper", version="6.0", lifespan=lifespan)

DEFAULT_ORIGINS = (
    "http://localhost:5173,http://localhost:3000,"
    "https://entrelineas-lectura-gera.urbanjay7.chatgpt.site"
)


def cors_origins():
    raw = os.getenv("CORS_ORIGINS", DEFAULT_ORIGINS)
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    expose_headers=["Retry-After"],
)

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.include_router(router, dependencies=[Depends(acceso)])
app.include_router(router, prefix="/api/v1", dependencies=[Depends(acceso)], include_in_schema=False)
