import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock
from time import monotonic
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from fastapi import HTTPException

from app.core.catalog_cache import catalogo
from app.services.providers import PROVEEDORES
from app.utils.browser import obtener_html
from app.utils.cache import Cache

_pool = ThreadPoolExecutor(max_workers=6)
_cache = Cache(0, 0)
_lock = Lock()
_estado = {}


def normalizar(texto):
    letras = unicodedata.normalize("NFKD", texto.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in letras if not unicodedata.combining(c))))


def fuentes(estado=False):
    with _lock:
        return [{"id": k, "nombre": p.nombre, "dominio": p.dominio, "solo_ficha": p.solo_ficha,
                 **(_estado.get(k, {"estado": "sin_datos"}) if estado else {})}
                for k, p in PROVEEDORES.items()]


def _consultar(nombre, q, pagina):
    inicio = monotonic()
    estado = "error"
    try:
        libros = PROVEEDORES[nombre].buscar(q, pagina)
        estado = "disponible"
        return libros
    finally:
        with _lock:
            _estado[nombre] = {"estado": estado, "fecha": datetime.now(timezone.utc).isoformat(),
                               "duracion_ms": round((monotonic()-inicio)*1000)}


def _fuente(nombre, q, pagina):
    clave = (nombre, q, pagina)
    return _cache.obtener(clave, lambda: catalogo(clave, lambda: _consultar(*clave)), lambda _: False)


def buscar_todas(q, pagina, fuente):
    q = " ".join(q.split())
    nombres = list(PROVEEDORES) if fuente == "todas" else [fuente]
    if len(q) < 2 or any(n not in PROVEEDORES for n in nombres):
        raise HTTPException(422, "Consulta o fuente inválida")
    tareas = {nombre: _pool.submit(_fuente, nombre, q, pagina) for nombre in nombres}
    resultados, fallos, vistos = [], [], set()
    grupos = {}
    for nombre, tarea in tareas.items():
        try:
            libros = tarea.result()
        except Exception:
            fallos.append(nombre)
            continue
        for libro in libros:
            if libro["url"] in vistos:
                continue
            vistos.add(libro["url"])
            clave = normalizar(libro["titulo"]) or libro["url"]
            grupos.setdefault(clave, []).append(len(resultados))
            resultados.append(dict(libro, fuente=nombre, solo_ficha=PROVEEDORES[nombre].solo_ficha,
                                   titulo_normalizado=clave))
    if len(fallos) == len(nombres):
        raise HTTPException(502, "No se pudo consultar el catálogo")
    return {"total": len(resultados), "pagina": pagina, "resultados": resultados,
            "grupos": [{"titulo": k, "indices": v} for k, v in grupos.items()],
            "fuentes_fallidas": fallos}


def buscar_en_pagina(url, q, max_resultados=100):
    """Busca obras dentro de un catálogo que la usuaria proporcione.

    No presupone clases CSS concretas: prueba tarjetas comunes y después
    recorre enlaces del mismo dominio. Los capítulos y enlaces de navegación
    se excluyen para no convertir un índice de lectura en un catálogo falso.
    """
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(422, "La página del catálogo no es válida")
    html = obtener_html(url, sitio=parsed.hostname)
    if not html:
        raise HTTPException(502, "No se pudo cargar la página del catálogo")
    soup = BeautifulSoup(html, "html.parser")
    consulta = normalizar(q)
    selectores = (
        "article a[href], .book a[href], .book-item a[href], .novel a[href], "
        ".novel-item a[href], .story a[href], .story-item a[href], "
        ".book-card a[href], li a[href], main a[href]"
    )
    enlaces = soup.select(selectores) or soup.select("a[href]")
    resultados, vistos = [], set()
    descartados = re.compile(
        r"/(?:chapter|capitulo|capítulo|read|leer|login|register|tag|category)/|"
        r"(?:next|previous|siguiente|anterior|comments?)\b",
        re.I,
    )
    for enlace in enlaces:
        href = enlace.get("href", "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        destino = urljoin(url, href)
        objetivo = urlsplit(destino)
        if (objetivo.scheme, objetivo.netloc) != (parsed.scheme, parsed.netloc):
            continue
        if destino in vistos or descartados.search(destino):
            continue
        contenedor = enlace.find_parent(["article", "li", "div", "section"])
        texto = enlace.get_text(" ", strip=True)
        if not texto:
            texto = enlace.get("title", "") or enlace.get("aria-label", "")
        if not texto and contenedor:
            encabezado = contenedor.select_one("h1, h2, h3, h4, .title, .book-title, .name")
            texto = encabezado.get_text(" ", strip=True) if encabezado else ""
        imagen = (contenedor.select_one("img") if contenedor else None)
        if not texto and imagen:
            texto = imagen.get("alt", "")
        titulo = " ".join(texto.split())
        if len(titulo) < 2 or len(titulo) > 180:
            continue
        descripcion = ""
        if contenedor:
            parrafo = contenedor.select_one(".synopsis, .sinopsis, .description, p")
            descripcion = parrafo.get_text(" ", strip=True) if parrafo else ""
        combinado = normalizar(f"{titulo} {descripcion}")
        if consulta and consulta not in combinado:
            continue
        vistos.add(destino)
        portada = None
        if imagen:
            portada = imagen.get("src") or imagen.get("data-src") or imagen.get("data-original")
            if portada:
                portada = urljoin(url, portada)
        resultados.append({
            "titulo": titulo,
            "url": destino,
            "portada": portada,
            "sinopsis": descripcion or None,
            "fuente": parsed.hostname.removeprefix("www."),
            "catalogo": url,
        })
        if len(resultados) >= max_resultados:
            break
    return {"total": len(resultados), "pagina": url, "resultados": resultados,
            "fuentes_fallidas": []}
