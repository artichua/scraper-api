import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock
from time import monotonic

from fastapi import HTTPException

from app.core.catalog_cache import catalogo
from app.services.providers import PROVEEDORES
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
