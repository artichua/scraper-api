"""Bloques de lectura sin transferir HTML ejecutable de la fuente."""
from urllib.parse import urljoin, urlsplit

from bs4 import Comment, NavigableString
from app.utils.text_parser import es_basura


def bloques_de(elemento, url):
    bloques = []
    fragmentos = []
    tipo = "parrafo"

    def cerrar():
        if not fragmentos:
            return
        texto = "".join(f["texto"] for f in fragmentos).strip()
        if texto and not es_basura(texto):
            bloques.append({"tipo": tipo, "fragmentos": fragmentos.copy()})
        fragmentos.clear()

    def visitar(nodo, estilos=()):
        nonlocal tipo
        if isinstance(nodo, Comment):
            return
        if isinstance(nodo, NavigableString):
            if nodo.strip() or fragmentos:
                fragmentos.append({"texto": str(nodo), "estilos": list(estilos)})
            return
        nombre = nodo.name
        if nombre in {"script", "style", "noscript", "svg", "iframe"}:
            return
        if nombre == "img":
            origen = nodo.get("data-src") or nodo.get("data-original") or nodo.get("src")
            if not origen or nodo.get("width") in ("0", "1") or nodo.get("height") in ("0", "1"):
                return
            try:
                enlace = urljoin(url, origen)
                destino = urlsplit(enlace)
                if destino.scheme in {"https", "http"} and destino.hostname and destino.username is None:
                    cerrar()
                    bloques.append({"tipo": "imagen", "url": enlace, "alt": nodo.get("alt", "")})
            except ValueError:
                pass
            return
        previo = tipo
        separador = nombre in ("p", "li", "br", "div", "section", "pre", "blockquote",
                                "h1", "h2", "h3", "h4", "h5", "h6", "figcaption")
        if separador:
            cerrar()
            if nombre.startswith("h"):
                tipo = "titulo"
            elif nombre == "blockquote":
                tipo = "cita"
        if nombre in ("em", "i"):
            estilos += ("cursiva",)
        if nombre in ("strong", "b"):
            estilos += ("negrita",)
        for hijo in nodo.children:
            visitar(hijo, estilos)
        if separador:
            cerrar()
            tipo = previo

    visitar(elemento)
    cerrar()
    return bloques


def texto_de(bloques):
    return "\n\n".join(" ".join("".join(f["texto"] for f in b["fragmentos"]).split())
                       for b in bloques if "fragmentos" in b)


def completar(datos, bloques):
    datos["bloques"] = bloques
    datos["imagenes"] = list(dict.fromkeys(b["url"] for b in bloques if b["tipo"] == "imagen"))
    if datos.get("contenido", "").strip().lower().endswith(("continuará...", "to be continued...",
                                                            "leer el resto", "continue reading")):
        datos.update(parcial=True, mensaje="Posible continuación pendiente")
    return datos
