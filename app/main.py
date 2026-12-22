from contextlib import asynccontextmanager
from app.utils.browser import cerrar_navegador
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.endpoints import router
from app.api import library
from app.core import accounts
import logging
import os

# Configuración central del logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("scraper-inteligente")

@asynccontextmanager
async def lifespan(app):
    accounts.iniciar()
    try:
        yield
    finally:
        cerrar_navegador()


app = FastAPI(title="AI Scraper", version="6.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Retry-After", "Content-Disposition"],
)

app.include_router(router)

app.include_router(accounts.router)
app.include_router(library.router)
