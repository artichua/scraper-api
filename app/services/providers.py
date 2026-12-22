"""Cada catálogo tiene un adaptador y un contrato de búsqueda común."""
from dataclasses import dataclass
from typing import Callable
from urllib.parse import quote, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from app.services.books import buscar_publicos
from app.utils.network import AGENTE, descargar


@dataclass(frozen=True)
class Proveedor:
    nombre: str
    dominio: str
    buscar: Callable
    solo_ficha: bool = False


def _get(url, tipo="application/json"):
    r = descargar(url, {"Accept": tipo, "User-Agent": AGENTE}, timeout=8)
    if r.status_code != 200:
        raise ValueError("Fuente no disponible")
    return r


def gutenberg(q, pagina):
    params = {"search": q}
    if pagina > 1:
        params["page"] = pagina
    return buscar_publicos("https://gutendex.com/books/?" + urlencode(params))["resultados"]


def wikisource(q, pagina):
    url = "https://es.wikisource.org/w/api.php?" + urlencode({
        "action": "query", "list": "search", "srsearch": q, "format": "json",
        "sroffset": (pagina-1)*10, "srnamespace": 0})
    data = _get(url).json()
    return [{"titulo": item["title"], "url": "https://es.wikisource.org/wiki/" +
             quote(item["title"].replace(" ", "_"), safe="/:"),
             "autor": None, "portada": None} for item in data["query"]["search"]]


def openlibrary(q, pagina):
    url = "https://openlibrary.org/search.json?" + urlencode({
        "q": q, "page": pagina, "limit": 10, "fields": "key,title,author_name,cover_i"})
    data = _get(url).json()
    return [{"titulo": item["title"], "url": "https://openlibrary.org" + item["key"],
             "autor": ", ".join(item.get("author_name", [])) or None,
             "portada": f"https://covers.openlibrary.org/b/id/{item['cover_i']}-M.jpg"
                        if item.get("cover_i") else None}
            for item in data["docs"] if item.get("key", "").startswith("/works/")]


def ciudadseva(q, pagina):
    base = "https://ciudadseva.com/"
    ruta = f"page/{pagina}/" if pagina > 1 else ""
    soup = BeautifulSoup(_get(base + ruta + "?" + urlencode({"s": q}), "text/html").text, "html.parser")
    libros = []
    for enlace in soup.select(".entry-title a[href]"):
        url = urljoin(base, enlace["href"])
        if url.startswith(base + "texto/"):
            libros.append({"titulo": enlace.get_text(" ", strip=True), "url": url,
                           "autor": None, "portada": None})
    return libros


def textos(q, pagina):
    # La búsqueda rápida de Textos.info solo publica una página de sugerencias.
    if pagina != 1 or q in {".", ".."}:
        return []
    base = "https://www.textos.info/"
    soup = BeautifulSoup(_get(base+"buscar/"+quote(q, safe=""), "text/html").text, "html.parser")
    libros = []
    for a in soup.select(".row h3 a[href]"):
        url = urljoin(base, a["href"])
        if not url.startswith(base) or len(urlsplit(url).path.strip("/").split("/")) != 2:
            continue
        autor = a.parent.parent.select_one("h3 + p a")
        img = a.find_parent(class_="row").select_one("img[src]")
        portada = urljoin(base, img["src"]) if img else None
        libros.append({"titulo": a.get_text(" ", strip=True), "url": url,
                       "autor": autor.get_text(" ", strip=True) if autor else None,
                       "portada": portada if portada and portada.startswith(base) else None})
    return libros


PROVEEDORES = {
    "gutenberg": Proveedor("Project Gutenberg", "gutenberg.org", gutenberg),
    "wikisource": Proveedor("Wikisource en español", "es.wikisource.org", wikisource),
    "openlibrary": Proveedor("Open Library", "openlibrary.org", openlibrary, True),
    "ciudadseva": Proveedor("Ciudad Seva", "ciudadseva.com", ciudadseva),
    "textos": Proveedor("Textos.info", "www.textos.info", textos, True),
}
