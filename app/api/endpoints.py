import os
import secrets
from typing import Annotated
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.models import Indice, Lectura, Novela
from app.core import jobs
from app.core.knowledge import conocimiento
from app.core.monitor import ejecutar, metricas
from app.services.books import ficha
from app.services.providers import PROVEEDORES
from app.services.scraper_service import scraper_inteligente, extraer_texto_dinamico
from app.services.search import buscar_en_pagina, buscar_todas, fuentes, normalizar
from app.utils.browser import obtener_html
from app.utils.text_parser import obtener_dominio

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
            "fuentes": "GET /fuentes",
            "estado_fuentes": "GET /fuentes/estado",
            "alternativas": "GET /alternativas?titulo=<titulo>",
            "imagenes": "GET /capitulo/imagenes?url=<url>",
            "lote": "POST /capitulos/lote",
            "trabajos": "POST /trabajos",
            "validar": "GET /validar?url=<url>",
            "health": "GET /health",
            "novela": "GET /novela?url=<url>",
            "actualizaciones": "GET /actualizaciones?url=<url>&ultimo_capitulo=1",
            "buscar": "GET /buscar?q=<titulo>",
            "buscar_catalogo": "GET /buscar/pagina?url=<catalogo>&q=<titulo>",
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
    max_paginas: int = Query(100, ge=1, le=100),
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
def leer_capitulo(url: str, max_paginas: int = Query(5, ge=1, le=10)):
    return ejecutar("leer", url, _leer, max_paginas)


def _leer(url, max_paginas):
    sitio = obtener_dominio(url)
    regla = SITE_RULES.get(sitio, {})
    forzar_pw = regla.get("requiere_playwright", False)
    
    res = extraer_texto_dinamico(url, sitio, forzar_pw, max_paginas)
    if res.get("acceso") != "libre":
        res.setdefault("mensaje", "No se pudo extraer el capítulo")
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
           pagina: int = Query(1, ge=1, le=100),
           fuente: str = Query("todas", json_schema_extra={"enum": ["todas", *PROVEEDORES]})):
    return ejecutar("buscar", q, buscar_todas, pagina, fuente)


@router.get("/buscar/pagina")
def buscar_pagina(
    url: str,
    q: str = Query(min_length=1, max_length=150),
    max_resultados: int = Query(100, ge=1, le=200),
):
    return ejecutar("buscar_catalogo", url, buscar_en_pagina, q, max_resultados)


@router.get("/actualizaciones")
def actualizaciones(url: str, ultimo_capitulo: float = Query(ge=0, allow_inf_nan=False),
                    volumen: int | None = Query(None, ge=0), max_paginas: int = Query(100, ge=1, le=100)):
    datos = ejecutar("actualizaciones", url, scraper_inteligente.extraer_capitulos, max_paginas)
    if datos.get("error"):
        raise HTTPException(502, datos["error"])
    caps = [c for c in datos["capitulos"] if volumen is None or c.get("volumen") == volumen]
    numeros = [c["numero"] for c in caps if "numero" in c]
    nuevos = [c for c in caps if c.get("numero", -1) > ultimo_capitulo]
    return {"hay_nuevos": bool(nuevos) if numeros else None, "total_nuevos": len(nuevos),
            "ultimo_capitulo": max(numeros, default=None), "capitulos": nuevos,
            "sin_numero": len(caps) - len(numeros)}


@router.get("/health")
def health():
    return {"estado": "activo", "api": "v1"}


@router.get("/fuentes")
def proveedores():
    return fuentes()


@router.get("/fuentes/estado")
def estado_proveedores():
    """Última consulta externa observada por el proceso."""
    return fuentes(estado=True)


@router.get("/alternativas")
def alternativas(titulo: str = Query(min_length=2, max_length=150),
                 excluir: str | None = None, pagina: int = Query(1, ge=1, le=100)):
    datos = ejecutar("buscar", titulo, buscar_todas, pagina, "todas")
    clave = normalizar(titulo)
    opciones = [r for r in datos["resultados"] if r["url"] != excluir and not r["solo_ficha"]
                and clave and clave in r["titulo_normalizado"]]
    opciones.sort(key=lambda r: r["titulo_normalizado"] != clave)
    return {"total": len(opciones), "resultados": opciones, "fuentes_fallidas": datos["fuentes_fallidas"]}


@router.get("/validar")
def validar(url: str):
    def comprobar(enlace):
        host = urlsplit(enlace).hostname
        fuente = next((k for k, p in PROVEEDORES.items()
                       if host.removeprefix("www.") == p.dominio.removeprefix("www.")), None)
        html = obtener_html(enlace)
        return {"fuente": fuente, "html_bytes": len(html.encode()) if html else 0,
                "accesible": bool(html), "modo": "catalogo" if fuente and PROVEEDORES[fuente].solo_ficha
                else "extraccion"}
    return ejecutar("validar", url, comprobar)


@router.get("/capitulo/imagenes")
def imagenes(url: str, max_paginas: int = Query(5, ge=1, le=10)):
    datos = ejecutar("leer", url, _leer, max_paginas)
    enlaces = datos.get("imagenes", [])
    return {"url": url, "acceso": datos["acceso"], "imagenes": enlaces, "total": len(enlaces)}


class Lote(BaseModel):
    urls: list[Annotated[str, Field(min_length=1, max_length=4096)]] = Field(min_length=1, max_length=10)
    max_paginas: int = Field(ge=1, le=5, default=2)


def _lote(datos):
    resultados = []
    restantes = 2_000_000
    for url in dict.fromkeys(datos.urls):
        if restantes <= 0:
            resultados.append({"url": url, "error": "Límite de respuesta alcanzado"})
            continue
        try:
            lectura = ejecutar("leer", url, _leer, datos.max_paginas)
            item = {k: v for k, v in lectura.items() if k not in {"bloques", "imagenes"}}
            tamano = len(item.get("contenido", "").encode())
            if tamano > restantes:
                item = {"url": url, "error": "Consulta este capítulo por separado"}
            else:
                restantes -= tamano
            resultados.append(item)
        except HTTPException as exc:
            resultados.append({"url": url, "error": exc.detail, "codigo": exc.status_code})
    return {"total": len(resultados), "resultados": resultados}


@router.post("/capitulos/lote")
def lote(datos: Lote):
    return _lote(datos)


@router.post("/trabajos", status_code=202)
def crear_trabajo(datos: Lote):
    return jobs.enviar(_lote, datos)


@router.get("/trabajos/{clave}")
def consultar_trabajo(clave: str):
    return jobs.consultar(clave)
