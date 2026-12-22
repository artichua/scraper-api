from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlencode

from fastapi import HTTPException

from app.services.books import buscar_publicos
from app.utils.cache import Cache
from app.utils.network import descargar, AGENTE

_pool = ThreadPoolExecutor(max_workers=6)
_cache = Cache(128, 180)


def _consultar(fuente, q, pagina):
    if fuente == "gutenberg":
        url = "https://gutendex.com/books/?" + urlencode({"search": q} if pagina == 1 else {"search": q, "page": pagina})
        return buscar_publicos(url)["resultados"]
    if fuente == "wikisource":
        url = "https://es.wikisource.org/w/api.php?" + urlencode({
            "action": "query", "list": "search", "srsearch": q, "format": "json",
            "sroffset": (pagina-1)*10, "srnamespace": 0})
    else:
        url = "https://openlibrary.org/search.json?" + urlencode({
            "q": q, "page": pagina, "limit": 10, "fields": "key,title,author_name,cover_i"})
    r = descargar(url, {"Accept": "application/json", "User-Agent": AGENTE}, timeout=8)
    if r.status_code != 200:
        raise ValueError("Fuente no disponible")
    data = r.json()
    if fuente == "wikisource":
        return [{"titulo": item["title"], "url": "https://es.wikisource.org/wiki/" +
                 quote(item["title"].replace(" ", "_"), safe="/:"),
                 "autor": None, "portada": None} for item in data["query"]["search"]]
    return [{"titulo": item["title"], "url": "https://openlibrary.org" + item["key"],
             "autor": ", ".join(item.get("author_name", [])) or None,
             "portada": f"https://covers.openlibrary.org/b/id/{item['cover_i']}-M.jpg"
                        if item.get("cover_i") else None}
            for item in data["docs"] if item.get("key", "").startswith("/works/")]


def _fuente(nombre, q, pagina):
    return _cache.obtener((nombre, q, pagina), lambda: _consultar(nombre, q, pagina), lambda _: True)


def buscar_todas(q, pagina, fuente):
    nombres = ["gutenberg", "wikisource", "openlibrary"] if fuente == "todas" else [fuente]
    tareas = {nombre: _pool.submit(_fuente, nombre, q, pagina) for nombre in nombres}
    resultados, fallos = [], []
    for nombre, tarea in tareas.items():
        try:
            libros = tarea.result()
        except Exception:
            fallos.append(nombre)
            continue
        resultados.extend(dict(libro, fuente=nombre, solo_ficha=nombre == "openlibrary")
                          for libro in libros)
    if len(fallos) == len(nombres):
        raise HTTPException(502, "No se pudo consultar el catálogo")
    return {"total": len(resultados), "pagina": pagina, "resultados": resultados,
            "fuentes_fallidas": fallos}
