import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from app.utils.browser import obtener_html
from app.utils.network import descargar


def ficha(url):
    html = obtener_html(url)
    if not html:
        raise ValueError("Página vacía")
    soup = BeautifulSoup(html, "html.parser")

    def leer(selector):
        tag = soup.select_one(selector)
        return (tag.get("content") or tag.get_text(" ", strip=True)) if tag else None

    libro = {}
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            datos = json.loads(script.get_text())
        except ValueError:
            continue
        elementos = datos if isinstance(datos, list) else [datos]
        for obj in elementos:
            if isinstance(obj, dict):
                if isinstance(obj.get("@graph"), list):
                    elementos.extend(obj["@graph"])
                if obj.get("@type") in ("Book", "Novel", "CreativeWorkSeries"):
                    libro = obj
                    break
        if libro:
            break

    def nombres(valor):
        if not isinstance(valor, list):
            valor = [valor]
        valores = [v.get("name") if isinstance(v, dict) else v for v in valor]
        return [v.strip() for v in valores if isinstance(v, str) and v.strip()]

    imagen = libro.get("image") or leer('meta[property="og:image"]') or leer('meta[name="twitter:image"]')
    if isinstance(imagen, list):
        imagen = next(iter(imagen), None)
    if isinstance(imagen, dict):
        imagen = imagen.get("url")
    portada = urljoin(url, imagen) if isinstance(imagen, str) and imagen else None
    if portada and urlsplit(portada).scheme not in ("https", "http"):
        portada = None
    generos = nombres(libro.get("genre") or leer('[itemprop="genre"], .genres, .generos'))
    autor = nombres(libro.get("author") or leer('meta[name="dc.creator"], meta[name="author"], [itemprop="author"], .author, .autor'))
    total = str(libro.get("numberOfChapters") or leer('[itemprop="numberOfChapters"]') or "")
    return {
        "url": url,
        "titulo": libro.get("name") or leer('meta[name="dc.title"], meta[property="og:title"]') or leer("h1") or leer("title") or url,
        "autor": ", ".join(autor) or None,
        "portada": portada,
        "sinopsis": libro.get("description") or leer('meta[property="og:description"], meta[name="description"]')
                    or leer(".synopsis, .sinopsis, [itemprop=description]"),
        "generos": [g.strip() for valor in generos for g in re.split("[,;]", valor) if g.strip()],
        "idioma": libro.get("inLanguage") or leer('meta[name="dc.language"]') or (soup.html and soup.html.get("lang")),
        "estado": libro.get("creativeWorkStatus") or leer(".status, .estado"),
        "total_capitulos": int(total) if re.fullmatch(r"[0-9]{1,9}", total) else None,
    }


def buscar_publicos(url):
    respuesta = descargar(url, {"Accept": "application/json"})
    if respuesta.status_code != 200:
        raise ValueError("Catálogo no disponible")
    datos = respuesta.json()
    libros = []
    for item in datos["results"]:
        formatos = item.get("formats", {})
        enlace = formatos.get("text/html")
        if enlace and urlsplit(enlace).scheme in ("http", "https"):
            libros.append({"titulo": item["title"], "url": enlace,
                           "autor": ", ".join(a["name"] for a in item["authors"]),
                           "portada": formatos.get("image/jpeg")})
    return {"total": len(libros), "resultados": libros}
