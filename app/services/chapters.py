"""Normalización independiente de la fuente. Los huecos son solo indicios."""
import re
from collections import Counter, defaultdict
from urllib.parse import urlsplit, urlunsplit, unquote

ETIQUETA = r"(?:cap[ií]tulo|cap|chapter|ch|episodio|episode|chapitre|kapitel|capitolo)"
ORDINAL = r"(\d{1,8}(?:[.,]\d{1,4})?|[ivxlcdm]{1,12})(?![a-z0-9])"
CAP = re.compile(r"(?<![a-z])" + ETIQUETA + r"[\s._:#–-]*" + ORDINAL, re.I)
VOL = re.compile(r"\b(?:vol(?:ume[n]?)?|tomo|libro|book)[\s._:#–-]*" + ORDINAL, re.I)
ROMANO = re.compile(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")
VALOR = dict(zip("IVXLCDM", (1, 5, 10, 50, 100, 500, 1000)))


def numero(texto):
    if not texto:
        return None
    if texto[0].isdigit():
        n = float(texto.replace(",", "."))
        return int(n) if n.is_integer() else n
    letras = texto.upper()
    if ROMANO.fullmatch(letras):
        valores = [VALOR[c] for c in letras] + [0]
        return sum(-a if a < b else a for a, b in zip(valores, valores[1:]))


def identificar(titulo, url):
    volumen = VOL.search(titulo)
    cap = CAP.search(titulo) or re.fullmatch(r"\s*" + ORDINAL + r"\s*", titulo, re.I)
    if not cap:
        cap = re.match(r"^(?:第(\d{1,8})[章話])", titulo) or re.match(
            r"^" + ORDINAL + r"[.):-]\s+", titulo, re.I)
    if not cap and not re.search(r"pr[oó]logo|ep[ií]logo|extra|interludio", titulo, re.I):
        cap = CAP.search(unquote(urlsplit(url).path.rsplit("/", 1)[-1]))
    return (numero(volumen[1]) if volumen else None, numero(cap[1]) if cap else None)


def canonica(url):
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username is not None:
        return None
    query = "&".join(p for p in u.query.split("&") if not re.match(r"(utm_\w+|fbclid|gclid)=", p, re.I))
    return urlunsplit((u.scheme, u.netloc.lower(), u.path or "/", query, u.fragment))


def organizar(resultado):
    vistos = set()
    grupos = defaultdict(list)
    unicos = []
    repetidos = resultado.get("duplicados", 0)
    for cap in resultado["capitulos"]:
        try:
            clave = canonica(cap["url"])
        except ValueError:
            continue
        if not clave:
            continue
        if clave in vistos:
            repetidos += 1
            continue
        vistos.add(clave)
        vol, n = identificar(cap["titulo"], cap["url"])
        if vol is not None:
            cap["volumen"] = vol
        if n is not None:
            cap["numero"] = n
            grupos[vol].append(n)
        unicos.append(cap)

    # Conservar posiciones de prólogos, extras y capítulos sin número.
    if resultado.get("fuente") != "gutenberg":
        ordenados = iter(sorted((c for c in unicos if "numero" in c),
                                key=lambda c: (c.get("volumen", 0), c["numero"])))
        unicos = [next(ordenados) if "numero" in c else c for c in unicos]
    huecos = []
    ambiguos = []
    for vol, nums in grupos.items():
        enteros = sorted({n for n in nums if isinstance(n, int)})
        for a, b in zip(enteros, enteros[1:]):
            if b > a + 1:
                huecos.append({"volumen": vol, "desde": a+1, "hasta": b-1})
        ambiguos.extend({"volumen": vol, "numero": n} for n, veces in Counter(nums).items() if veces > 1)
    resultado.update(capitulos=unicos, total=len(unicos), duplicados=repetidos,
                     posibles_faltantes=huecos, numeros_repetidos=ambiguos)
    return resultado
