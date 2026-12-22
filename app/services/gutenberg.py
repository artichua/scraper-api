"""Libros con un índice interno y todos los capítulos en un mismo HTML."""
from functools import lru_cache
from time import monotonic
from urllib.parse import quote, unquote, urldefrag, urlsplit

from bs4 import BeautifulSoup

from app.utils.browser import obtener_html


def es_libro(url):
    u = urlsplit(url)
    return u.hostname in {"www.gutenberg.org", "gutenberg.org"} and (
        u.path.startswith("/cache/epub/") or u.path.startswith("/ebooks/") or u.path.startswith("/files/")
    )


@lru_cache(maxsize=3)
def _secciones(base, intervalo):
    html = obtener_html(base)
    if not html:
        raise ValueError("Libro no disponible")
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select("header, footer, script, style, .pg-boilerplate"):
        tag.decompose()
    enlaces = {}
    for a in soup.select('a[href^="#"]'):
        nombre = " ".join(a.stripped_strings)
        if nombre and not a.find_parent(["sup", ".footnote"]) and not a.get("role") == "doc-noteref":
            enlaces.setdefault(unquote(a["href"][1:]), nombre[:180])

    secciones = {}
    actual = None
    for tag in soup.find_all(True):
        clave = tag.get("id") or tag.get("name")
        if clave and clave in enlaces and not clave.lower().startswith(("fn", "note", "footnote")):
            actual = clave
            secciones[actual] = []
        if actual and tag.name in ("p", "pre", "blockquote") and not tag.find_parent("blockquote"):
            secciones[actual].append(" ".join(tag.stripped_strings))

    textos = {k: (enlaces[k], "\n\n".join(v)) for k, v in secciones.items() if v}
    if not textos:
        texto = "\n\n".join(p.get_text(" ", strip=True) for p in soup.select("p,pre"))
        if texto:
            textos["libro"] = ("Texto completo", texto)
    return textos


def indice(url):
    base = urldefrag(url).url
    partes = _secciones(base, int(monotonic() // 300))
    caps = [{"titulo": titulo, "url": base + "#" + quote(k, safe="")} for k, (titulo, _) in partes.items()]
    return {"total": len(caps), "capitulos": caps, "fuente": "gutenberg"}


def leer(url):
    base, clave = urldefrag(url)
    partes = _secciones(base, int(monotonic() // 300))
    parte = partes.get(unquote(clave))
    if not parte:
        return {"url": url, "acceso": "bloqueado", "mensaje": "Selecciona una sección del índice"}
    return {"url": url, "acceso": "libre", "contenido": parte[1]}
