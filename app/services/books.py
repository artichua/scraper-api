import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from app.utils.browser import obtener_html
from app.utils.network import descargar, AGENTE
from app.utils.language import idioma


# Keep the categories predictable for the app.  We only normalize genres that
# the page explicitly exposes; we do not guess a genre from the chapter text.
_GENRE_ALIASES = {
    "horror": "Terror",
    "terror": "Terror",
    "thriller": "Suspenso",
    "suspense": "Suspenso",
    "suspenso": "Suspenso",
    "mystery": "Misterio",
    "misterio": "Misterio",
    "romance": "Romance",
    "love": "Romance",
    "fantasy": "Fantasía",
    "fantasia": "Fantasía",
    "fantasía": "Fantasía",
    "science fiction": "Ciencia ficción",
    "sci fi": "Ciencia ficción",
    "ciencia ficcion": "Ciencia ficción",
    "ciencia ficción": "Ciencia ficción",
    "adventure": "Aventura",
    "aventura": "Aventura",
    "action": "Acción",
    "accion": "Acción",
    "acción": "Acción",
    "drama": "Drama",
    "comedy": "Comedia",
    "comedia": "Comedia",
    "historical": "Histórico",
    "historico": "Histórico",
    "histórico": "Histórico",
    "school life": "Escolar",
    "escolar": "Escolar",
}


def normalizar_generos(valores):
    generos = []
    for valor in valores:
        for item in re.split(r"[,;/|]", str(valor)):
            nombre = re.sub(r"\s+", " ", item).strip()
            if not nombre:
                continue
            generos.append(_GENRE_ALIASES.get(nombre.casefold(), nombre))
    return list(dict.fromkeys(generos))


def ficha(url):
    html = obtener_html(url)
    if not html:
        raise ValueError("Página vacía")
    soup = BeautifulSoup(html, "html.parser")

    def leer(selector):
        tag = soup.select_one(selector)
        if tag:
            return tag.get("content") or tag.get("data-src") or tag.get("src") or tag.get_text(" ", strip=True)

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
                tipos = obj.get("@type", [])
                if isinstance(tipos, str):
                    tipos = [tipos]
                if isinstance(tipos, list) and any(t in ("Book", "Novel", "CreativeWorkSeries", "Audiobook") for t in tipos):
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
    imagen = imagen or leer("img[itemprop=image], .cover img, .book-cover img, .summary_image img, #product_gallery img")
    if isinstance(imagen, list):
        imagen = next(iter(imagen), None)
    if isinstance(imagen, dict):
        imagen = imagen.get("url") or imagen.get("contentUrl")
    portada = urljoin(url, imagen) if isinstance(imagen, str) and imagen else None
    if portada and urlsplit(portada).scheme not in ("https", "http"):
        portada = None
    generos = nombres(libro.get("genre") or [
        t.get("content") or t.get_text(" ", strip=True)
        for t in soup.select('[itemprop="genre"], .genres a, .genres-content a, meta[name="dc.subject"], meta[property="book:tag"]')
    ] or leer(".genres,.generos"))
    autor = nombres(libro.get("author") or leer('meta[name="dc.creator"], meta[name="author"], meta[property="book:author"], [itemprop="author"], .author, .autor, .author-content, .work-title .authors'))
    total = str(libro.get("numberOfChapters") or leer('[itemprop="numberOfChapters"]') or "")
    def campo(clave, selector):
        valores = nombres(libro.get(clave)) or nombres(leer(selector))
        return valores[0] if valores else None

    resumen = campo("description", 'meta[property="og:description"], meta[name="description"], meta[name="twitter:description"]')
    resumen = resumen or leer(".synopsis, .sinopsis, [itemprop=description], .summary__content, #product_description + p")
    declarado = libro.get("inLanguage") or leer('meta[name="dc.language"], [itemprop=inLanguage]')
    muestra = resumen or soup.get_text(" ", strip=True)[:5000]
    estado = campo("creativeWorkStatus", ".status, .estado, [itemprop=creativeWorkStatus]")
    finalizada = None
    if estado:
        if re.search(r"\b(en curso|publicando|ongoing|en progreso|incomplet[ao]|no finalizad[ao])\b", estado, re.I):
            finalizada = False
        elif re.search(r"\b(finalizad[ao]|complet[ao]|completed|finished|terminad[ao])\b", estado, re.I):
            finalizada = True
    return {
        "url": url,
        "finalizada": finalizada,
        "isbn": campo("isbn", '[itemprop=isbn], meta[property="book:isbn"]'),
        "editorial": campo("publisher", '[itemprop=publisher], meta[name="dc.publisher"]'),
        "fecha_publicacion": campo("datePublished", '[itemprop=datePublished], meta[property="book:release_date"]'),
        "titulo": campo("name", 'meta[name="dc.title"], meta[property="og:title"], meta[name="twitter:title"]') or leer("h1") or leer("title") or url,
        "autor": ", ".join(autor) or None,
        "portada": portada,
        "sinopsis": resumen,
        "generos": normalizar_generos(generos),
        "idioma": idioma(muestra, declarado) or idioma("", soup.html and soup.html.get("lang")),
        "estado": estado,
        "total_capitulos": int(total) if re.fullmatch(r"[0-9]{1,9}", total) else None,
    }


def buscar_publicos(url):
    respuesta = descargar(url, {"Accept": "application/json", "User-Agent": AGENTE}, timeout=15)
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
