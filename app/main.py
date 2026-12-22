from contextlib import asynccontextmanager
from app.utils.browser import cerrar_navegador
from fastapi import FastAPI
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000").split(","),
    allow_methods=["GET"],
    allow_headers=["*"],
    expose_headers=["Retry-After"],
)

app.include_router(router)
