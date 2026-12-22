from urllib.parse import urlencode
from app.api.models import Indice, Lectura, Novela
from app.services.books import buscar_publicos, ficha
import os
import secrets
from fastapi import APIRouter, Query, Header, Depends, HTTPException
from app.core.monitor import ejecutar, metricas

from app.core.knowledge import conocimiento
from app.services.scraper_service import scraper_inteligente, extraer_texto_dinamico
from app.utils.browser import obtener_html
from app.utils.text_parser import obtener_dominio
from bs4 import BeautifulSoup

router = APIRouter()


def administrador(x_admin_key: str = Header(default="")):
    clave = os.getenv("ADMIN_KEY")
    if not clave or not secrets.compare_digest(x_admin_key.encode(), clave.encode()):
        raise HTTPException(403, "Diagnóstico restringido")


# Algunas reglas fallback como en la v anterior (opcionales)
SITE_RULES = {}

@router.get("/")
def inicio():
    return {
        "estado": "activo",
        "version": "6.0.0-clean",
        "tipo": "scraper inteligente (clean architecture)",
        "sitios_aprendidos": len(conocimiento.listar()),
        "endpoints": {
            "novela": "GET /novela?url=<url>",
            "buscar": "GET /buscar?q=<titulo>",
            "listar_capitulos_inteligente": "GET /capitulos/inteligente?url=<url>&extraer_texto=true",
            "conocimiento": "GET /conocimiento",
            "leer_capitulo": "GET /leer?url=<url>",
            "metricas": "GET /metricas",
            "debug": "GET /debug?url=<url>",
        }
    }

@router.get("/capitulos/inteligente", response_model=Indice, response_model_exclude_unset=True)
def listar_capitulos_inteligente(
    url: str, 
    max_paginas: int = Query(10, ge=1, le=20),
    extraer_texto: bool = Query(False, description="Extraer texto de los primeros capítulos"), 
    max_textos: int = Query(3, ge=1, le=10, description="Máximo de capítulos a extraer texto completo")
):
    return ejecutar("capitulos", url, scraper_inteligente.extraer_capitulos,
                    max_paginas, extraer_texto, max_textos)


@router.get("/metricas", dependencies=[Depends(administrador)])
def ver_metricas():
    return metricas()


@router.get("/conocimiento", dependencies=[Depends(administrador)])
def ver_conocimiento():
    sitios = conocimiento.listar()
    return {
        "total_sitios_aprendidos": len(sitios),
        "sitios": [
            {
                "dominio": s.dominio,
                "selector_contenido": s.selector_contenido,
                "patron_capitulo": s.patron_url_capitulo,
                "tipo_paginacion": s.tipo_paginacion,
                "requiere_js": s.requiere_playwright,
                "confianza": s.confianza,
                "veces_usado": s.veces_usado,
                "veces_exitoso": s.veces_exitoso,
                "ejemplos": [u.split("?")[0].split("#")[0] for u in s.ejemplos_urls[:3]]
            }
            for s in sitios
        ]
    }

@router.get("/leer", response_model=Lectura, response_model_exclude_unset=True)
def leer_capitulo(url: str):
    return ejecutar("leer", url, _leer)


def _leer(url):
    sitio = obtener_dominio(url)
    regla = SITE_RULES.get(sitio, {})
    forzar_pw = regla.get("requiere_playwright", False)
    
    res = extraer_texto_dinamico(url, sitio, forzar_pw)
    if res.get("acceso") != "libre":
        res["mensaje"] = "Posible fallo en la extracción inteligente o bloqueo detectado."
    return res

@router.get("/debug", dependencies=[Depends(administrador)])
def debug(url: str):
    return ejecutar("debug", url, _debug)


def _debug(url):
    sitio = obtener_dominio(url)
    regla = SITE_RULES.get(sitio, {})
    
    html = obtener_html(url, forzar_playwright=regla.get("requiere_playwright", False), sitio=sitio)
    if not html:
        return {"error": "HTML bloqueado o nulo"}
    
    soup = BeautifulSoup(html, "html.parser")
    
    return {
        "url": url,
        "dominio": sitio,
        "tiene_regla": bool(regla),
        "html_bytes": len(html),
        "titulo": soup.title.string if soup.title else None,
        "primeros_500_caracteres": html[:500]
    }


def obtener_ficha(url):
    return Novela.model_validate(ficha(url)).model_dump()


@router.get("/novela", response_model=Novela)
def novela(url: str):
    return ejecutar("novela", url, obtener_ficha)


@router.get("/buscar")
def buscar(q: str = Query(min_length=2, max_length=150),
           pagina: int = Query(1, ge=1, le=100)):
    """Consulta el catálogo público de Project Gutenberg mediante Gutendex."""
    url = "https://gutendex.com/books/?" + urlencode({"search": q, "page": pagina})
    return ejecutar("buscar", url, buscar_publicos)
