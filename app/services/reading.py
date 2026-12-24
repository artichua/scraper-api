import re
from urllib.parse import parse_qsl, urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup

from app.utils.language import idioma
from app.utils.text_parser import encontrar_mejor_contenedor_texto, es_contenedor_basura
from app.services.content import bloques_de, completar, texto_de


def _base(url):
    u = urlsplit(url)
    path = re.sub(r"/(?:page|pagina)/\d+/?$", "", u.path, flags=re.I)
    query = [(k, v) for k, v in parse_qsl(u.query) if k.lower() not in ("page", "pagina", "pg", "pageno")]
    return path.rstrip("/"), query


def continuacion(soup, actual):
    origen = urlsplit(actual)
    for a in soup.select(
        'a[href], link[rel~=next][href], [data-next-url], [data-next-page], '
        '[data-page][class*="next" i]'
    ):
        texto = (a.get("aria-label") or a.get_text(" ", strip=True)).lower()
        has_data_next = any(
            a.get(key) for key in ("data-next-url", "data-next-page")
        )
        if not (
            has_data_next
            or "next" in a.get("rel", [])
            or re.search(r"next page|página siguiente|siguiente página|siguiente|›|»", texto)
        ):
            continue
        if re.search(r"cap[ií]tulo|chapter|episode", texto):
            continue
        href = a.get("href") or a.get("data-url") or a.get("data-next-url")
        if not href:
            page = a.get("data-page") or a.get("data-next-page")
            if page and str(page).isdigit():
                from urllib.parse import parse_qsl, urlencode, urlunsplit
                current = urlsplit(actual)
                query = dict(parse_qsl(current.query, keep_blank_values=True))
                query["page"] = str(page)
                href = urlunsplit((current.scheme, current.netloc, current.path,
                                   urlencode(query), ""))
        if not href:
            continue
        url = urldefrag(urljoin(actual, href)).url
        destino = urlsplit(url)
        if (destino.scheme, destino.netloc) != (origen.scheme, origen.netloc):
            continue
        if _base(url) == _base(actual) and url != actual and re.search(
                r"[?&](?:page|pagina|pg|pageno)=\d+|/(?:page|pagina)/\d+", url, re.I):
            return url
    return None


def leer_paginas(url, descargar, limite):
    actual = urldefrag(url).url
    vistos, partes, bloques = set(), [], []
    aviso = None
    lang = None
    while actual:
        if actual in vistos or len(vistos) >= limite:
            aviso = "Ciclo de paginación o límite alcanzado"
            break
        vistos.add(actual)
        try:
            html = descargar(actual)
        except Exception:
            html = None
        if not html:
            aviso = "No se pudo descargar la página"
            break
        soup = BeautifulSoup(html, "html.parser")
        siguiente = continuacion(soup, actual)
        if not lang and soup.html:
            lang = soup.html.get("lang")
        for tag in soup.find_all(es_contenedor_basura):
            tag.decompose()
        for tag in soup.select("script,style,noscript,nav,header,footer,aside,"
                               ".comments,#comments,.sidebar,.navigation,#navigation,"
                               ".footer,.header,.menu,.top-bar,.pagination,.mw-editsection,"
                               ".noprint,.pagenum,.ws-noexport,a[rel~=next]"):
            if getattr(tag, "parent", None):
                tag.decompose()
        candidatos = soup.select(".mw-parser-output, .reading-content, #chapter-content, "
                                   ".chapter-content, .chapter-body, .chapter-inner, [itemprop=articleBody], "
                                   ".text-left .cha-words, .entry-content, #chr-content, .noveltext, "
                                   ".comic-content, .manga-content, .chapter-images, "
                                   ".wp-manga-chapter-img, .page-break")
        elemento = max(candidatos, key=lambda tag: len(tag.get_text(strip=True)), default=None)
        if not elemento:
            elemento = encontrar_mejor_contenedor_texto(soup) or soup.select_one("article, main")
        if not elemento:
            posibles_imagenes = soup.find_all(["div", "section", "article", "main"])
            elemento = max(
                posibles_imagenes,
                key=lambda tag: len(tag.select("img[src], img[data-src], img[data-original]")),
                default=None,
            )
        nuevos = bloques_de(elemento, actual) if elemento else []
        cuerpo = texto_de(nuevos)
        if not cuerpo and nuevos:
            bloques.extend(nuevos)
        if not cuerpo or cuerpo in partes:
            aviso = "Página vacía o repetida"
            break
        partes.append(cuerpo)
        bloques.extend(nuevos)
        actual = siguiente
    contenido = "\n\n".join(partes)
    tiene_imagenes = any(b["tipo"] == "imagen" for b in bloques)
    if len(contenido) <= 100 and not tiene_imagenes:
        return completar({"url": url, "acceso": "bloqueado", "mensaje": aviso or "Texto insuficiente"},
                         [b for b in bloques if b["tipo"] == "imagen"])
    return completar({"url": url, "acceso": "libre", "contenido": contenido, "idioma": idioma(contenido) or idioma("", lang),
            "paginas": len(partes), "parcial": bool(aviso), **({"mensaje": aviso} if aviso else {})}, bloques)
