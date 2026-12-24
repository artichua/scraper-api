import re
import logging
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlsplit, unquote
from bs4 import BeautifulSoup

from app.core.knowledge import conocimiento, SitioAprendido
from app.services.detector_service import DetectorInteligente
from app.services import gutenberg
from app.utils.browser import obtener_html
from app.utils.network import descargar
from app.utils.text_parser import obtener_dominio
from app.services.chapters import organizar, CAP
from app.services.reading import leer_paginas
from app.utils.language import idioma

logger = logging.getLogger("scraper-inteligente")

def extraer_texto_dinamico(url: str, dominio: str, forzar_pw: bool = False, max_paginas: int = 5) -> dict:
    if gutenberg.es_libro(url):
        datos = gutenberg.leer(url)
        if datos.get("contenido"):
            datos.update(idioma=idioma(datos["contenido"]), paginas=1)
            datos.setdefault("parcial", False)
        return datos
    return leer_paginas(url, lambda u: obtener_html(u, forzar_playwright=forzar_pw, sitio=dominio),
                        max_paginas)


class ScraperInteligente:
    """Scraper que usa aprendizaje automático y mejora con el tiempo"""
    
    def __init__(self):
        self.detector = DetectorInteligente()
    
    def extraer_capitulos(self, url: str, max_paginas: int = 10, extraer_texto: bool = False, max_textos: int = 3) -> Dict:
        # Normalizar URL móvil de webnovel a la versión escritorio
        url = self._normalizar_url(url)

        dominio = obtener_dominio(url)
        sitio_conocido = conocimiento.obtener(dominio)

        # Soporte especial para webnovel.com: usar su API JSON de capítulos
        resultado = None
        if gutenberg.es_libro(url):
            resultado = gutenberg.indice(url)
        elif dominio == "webnovel.com":
            resultado = self._extraer_webnovel(url, max_paginas)
        if resultado is None:
            if sitio_conocido and sitio_conocido.confianza > 0.5:
                resultado = self._extraer_con_conocimiento(url, sitio_conocido, max_paginas)
            else:
                resultado = self._extraer_y_aprender(url, max_paginas)
        resultado.setdefault("capitulos", [])
        organizar(resultado)
            
        if extraer_texto and resultado.get("capitulos"):
            count = 0
            for cap in resultado["capitulos"]:
                if count >= max_textos:
                    break
                # Validar capítulos de paga antes de intentar extraer
                if cap.get("es_paga"):
                    cap["contenido_error"] = cap.get("mensaje")
                    continue
                try:
                    contenido_res = extraer_texto_dinamico(cap["url"], dominio, sitio_conocido.requiere_playwright if sitio_conocido else False)
                    if contenido_res.get("acceso") == "libre":
                        cap["contenido"] = contenido_res.get("contenido")
                        for campo in ("idioma", "paginas", "parcial"):
                            if campo in contenido_res:
                                cap[campo] = contenido_res[campo]
                    else:
                        cap["contenido_error"] = contenido_res.get("mensaje")
                except Exception:
                    cap["contenido_error"] = "Error al obtener el capítulo"
                count += 1
                
        return resultado
    
    def _extraer_con_conocimiento(self, url: str, sitio: SitioAprendido, max_paginas: int, html_inicial: Optional[str] = None) -> Dict:
        logger.info(f"Usando conocimiento previo para {sitio.dominio} (confianza: {sitio.confianza:.2f})")
        
        todos_capitulos = []
        duplicados = 0
        vistos = set()
        
        forzar_pw = sitio.requiere_playwright
        html = html_inicial or obtener_html(url, forzar_playwright=forzar_pw, sitio=sitio.dominio)
        if not html:
            conocimiento.registrar_resultado(sitio, False)
            return {"total": 0, "error": "No se pudo obtener la URL principal, posible bloqueo persistente"}
        
        soup = BeautifulSoup(html, "html.parser")
        
        caps = self._extraer_capitulos_soup(soup, url, sitio)
        reaprendido = False
        if html_inicial is None and (not caps or (
                sitio.patron_url_capitulo and not any(
                    re.search(sitio.patron_url_capitulo, c["url"], re.I) for c in caps))):
            # Revisa la página actual sin contar otra extracción ni duplicar la descarga.
            candidato = self.detector.aprender_de_sitio(url, html, reiniciar=True)
            if candidato.requiere_playwright and not forzar_pw and not caps:
                render = obtener_html(url, forzar_playwright=True, sitio=sitio.dominio)
                if render:
                    soup = BeautifulSoup(render, "html.parser")
                    candidato = self.detector.aprender_de_sitio(url, render, reiniciar=True)
                    candidato.requiere_playwright = True
            alternativos = self._extraer_capitulos_soup(soup, url, candidato)
            if alternativos and len(alternativos) >= len(caps):
                sitio, caps = candidato, alternativos
                forzar_pw = sitio.requiere_playwright
                reaprendido = True
        for cap in caps:
            if cap["url"] in vistos:
                duplicados += 1
            else:
                vistos.add(cap["url"])
                todos_capitulos.append(cap)
        
        # Intentar paginación via API de catálogo (ej. buenovela: /book_catalog/{ID}/{pagina})
        id_libro = self._extraer_id_libro(url)
        paginacion_limitada = False
        if id_libro:
            caps_catalogo = self._extraer_catalogo_paginado(url, id_libro, forzar_pw, sitio, max_paginas)
            for cap in caps_catalogo:
                if cap["url"] in vistos:
                    duplicados += 1
                else:
                    vistos.add(cap["url"])
                    todos_capitulos.append(cap)
        else:
            paginas_vistas = {url}
            pagina_actual = url
            for _ in range(max_paginas - 1):
                siguiente = self._obtener_siguiente_pagina(soup, pagina_actual, sitio)
                if not siguiente or siguiente in paginas_vistas:
                    break
                
                paginas_vistas.add(siguiente)
                html = obtener_html(siguiente, forzar_playwright=forzar_pw, sitio=sitio.dominio)
                if not html: break
                soup = BeautifulSoup(html, "html.parser")
                caps = self._extraer_capitulos_soup(soup, siguiente, sitio)
                
                nuevos = 0
                for cap in caps:
                    if cap["url"] in vistos:
                        duplicados += 1
                    else:
                        vistos.add(cap["url"])
                        todos_capitulos.append(cap)
                        nuevos += 1
                
                # Una página puede repetir enlaces ya vistos y aun así tener
                # una continuación válida. La URL siguiente y el conjunto de
                # páginas visitadas determinan cuándo terminó el índice.
                pagina_actual = siguiente
            else:
                paginacion_limitada = self._obtener_siguiente_pagina(
                    soup, pagina_actual, sitio
                ) is not None
        
        confianza = conocimiento.registrar_resultado(
            sitio, bool(todos_capitulos), aprendido=html_inicial is not None or reaprendido
        )
        
        return {
            "total": len(todos_capitulos),
            "capitulos": todos_capitulos,
            "aprendido_de": sitio.dominio,
            "duplicados": duplicados,
            "confianza": confianza,
            "paginacion_limitada": paginacion_limitada,
        }
    
    def _extraer_y_aprender(self, url: str, max_paginas: int) -> Dict:
        logger.info(f"Aprendiendo de nuevo sitio: {url}")
        
        html = obtener_html(url, sitio="nuevo")
        if not html:
             return {"total": 0, "error": "No se pudo obtener la URL principal para aprender, posible bloqueo persistente"}
        
        sitio = self.detector.aprender_de_sitio(url, html)
        if sitio.requiere_playwright and not self._extraer_capitulos_soup(BeautifulSoup(html, "html.parser"), url, sitio):
            render = obtener_html(url, forzar_playwright=True)
            if render:
                html = render
                sitio = self.detector.aprender_de_sitio(url, html)
                sitio.requiere_playwright = True
        return self._extraer_con_conocimiento(url, sitio, max_paginas, html_inicial=html)
    
    def _es_capitulo_paga(self, elemento_a) -> bool:
        """Determina si un capítulo requiere pago verificando íconos, texto o clases"""
        indicios_texto = ["premium", "locked", "advanced chapter", "buy", "coin", "patreon", "🔒", "🪙", "🔐", "privilege", "unlock", "subscription"]
        
        texto_link = elemento_a.get_text(strip=True).lower()
        clases_link = " ".join(elemento_a.get("class", [])).lower()
        
        padre = elemento_a.parent
        texto_padre = padre.get_text(strip=True).lower() if padre and padre.name == "li" else ""
        clases_padre = " ".join(padre.get("class", [])).lower() if padre else ""
        
        texto_total = texto_link + " " + texto_padre + " " + clases_link + " " + clases_padre
        
        return any(indicio in texto_total for indicio in indicios_texto)
    
    def _titulo_desde_url(self, url_abs: str) -> str:
        """Extrae un título legible desde el slug de la URL cuando el texto del enlace es un preview largo."""
        from urllib.parse import urlparse, unquote
        path = unquote(urlparse(url_abs).path)
        # Tomar el último segmento del path y limpiar
        slug = path.rstrip("/").split("/")[-1]
        # Eliminar ID numérico al final (ej. _8161529)
        slug = re.sub(r'_\d+$', '', slug)
        # Reemplazar guiones por espacios y capitalizar
        return slug.replace("-", " ").replace("_", " ").strip()
    
    def _extraer_capitulos_soup(self, soup: BeautifulSoup, url: str, sitio: SitioAprendido) -> List[Dict]:
        capitulos = []
        contenedores = soup.select(".mw-parser-output, .chapter-list, #list-chapter, .listing-chapters_wrap, .wp-manga-chapter-list, #chapters")
        raiz = max(
            contenedores,
            key=lambda tag: len(tag.select("a[href], [data-href], [data-url]")),
            default=None,
        )
        for a in (raiz or soup).select("a[href], [data-href], [data-url]"):
            href = (
                a.get("href") or a.get("data-href") or a.get("data-url") or ""
            ).strip()
            texto = a.get_text(" ", strip=True) or a.get("title") or a.get("aria-label")
            if not href or not texto or href.startswith("#") or a.find_parent(["nav", "footer"]):
                continue
            try:
                url_abs = urljoin(url, href)
                destino = urlsplit(url_abs)
                if destino.scheme not in ("http", "https") or not destino.hostname or destino.username:
                    continue
            except ValueError:
                continue
            url_lower = url_abs.lower()
            texto_titulo = self._titulo_desde_url(url_abs) if len(texto) > 150 else texto
            texto_lower = texto_titulo.casefold()
            ruta = unquote(destino.path)
            if re.search(r"/(?:page|pagina)/\d+|[?&](?:page|pagina)=\d+", url_abs, re.I):
                continue
            if "next" in a.get("rel", []) or "prev" in a.get("rel", []):
                continue
            en_lista_de_capitulos = bool(a.find_parent(
                class_=re.compile(r"chapter|capitulo|episode|chapters", re.I)
            ))
            titulo_numerico = bool(re.fullmatch(
                r"\s*(?:#\s*)?\d{1,8}(?:[.,]\d{1,4})?\s*", texto_titulo
            ))
            es_capitulo = bool(
                CAP.search(texto_titulo) or CAP.search(ruta.rsplit("/", 1)[-1])
                or re.match(r"^(?:pr[oó]logo|ep[ií]logo|prologue|epilogue|interludio|side story)\b", texto_lower)
                or re.match(r"^(?:\d{1,5}[.):-]\s+|第\d+[章話])", texto_titulo)
                or titulo_numerico
                or en_lista_de_capitulos
                or (raiz and "mw-parser-output" not in raiz.get("class", []))
                or (sitio and sitio.patron_url_capitulo and re.search(sitio.patron_url_capitulo, url_abs, re.I))
            )
            if texto_lower in ["next", "prev", "previous", "anterior", "siguiente", "home", "inicio",
                               "leer más", "leer mas", "read more", "continua", "ver más"]:
                es_capitulo = False
                
            # Excluir URLs que claramente no son capítulos
            exclusiones = [
                "/profile/", "/author/", "/tag/", "/category/", "/login", "/register",
                "javascript:", "mailto:", "wp-login", ".jpg", ".png", "disqus.com", "blogger.com/profile",
                "facebook.com", "twitter.com", "discord.gg", "/book_catalog/",
            ]
            # Excluir links que apuntan a la página del libro (misma URL base sin subcapítulo)
            if url_abs.rstrip("/") == url.rstrip("/"):
                es_capitulo = False
            if any(ex in url_lower for ex in exclusiones):
                es_capitulo = False
            
            if es_capitulo:
                obj = {"titulo": texto_titulo[:120], "url": url_abs}
                if self._es_capitulo_paga(a):
                    obj["es_paga"] = True
                    obj["mensaje"] = "Este capítulo aparentemente es de paga o requiere acceso premium."
                
                capitulos.append(obj)
        
        return capitulos
    
    def _obtener_siguiente_pagina(self, soup: BeautifulSoup, url_actual: str, sitio: SitioAprendido) -> Optional[str]:
        base = url_actual
        actual = urlsplit(url_actual)

        def valida(enlace):
            if not enlace:
                return None
            href = (
                enlace.get("href")
                or enlace.get("data-href")
                or enlace.get("data-url")
                or enlace.get("data-next-url")
            )
            if not href:
                page = enlace.get("data-page") or enlace.get("data-next-page")
                if page and str(page).isdigit():
                    from urllib.parse import parse_qsl, urlencode, urlunsplit
                    query = dict(parse_qsl(actual.query, keep_blank_values=True))
                    query["page"] = str(page)
                    href = urlunsplit((actual.scheme, actual.netloc, actual.path,
                                       urlencode(query), ""))
            if not href:
                return None
            destino = urlsplit(urljoin(base, href))
            if (destino.scheme, destino.netloc) != (actual.scheme, actual.netloc):
                return None
            return urljoin(base, href)

        enlace = soup.select_one(
            'a[rel~=next][href], link[rel~=next][href], '
            'a.next[href], a.next-page[href], a.pagination-next[href], '
            '[data-next-url], [data-next-page], [data-page][class*="next" i]'
        )
        siguiente = valida(enlace)
        if siguiente:
            return siguiente

        textos = re.compile(
            r"\b(?:next(?:\s+page)?|siguiente(?:\s+p[aá]gina)?|older|"
            r"m[aá]s antigu[oa])\b|[→»›]",
            re.I,
        )
        for a in soup.select("a[href]"):
            texto = " ".join([
                a.get_text(" ", strip=True), a.get("aria-label", ""), a.get("title", "")
            ]).strip()
            if textos.search(texto) and not re.search(
                r"cap[ií]tulo|chapter|episode|episodio", texto, re.I
            ):
                siguiente = valida(a)
                if siguiente:
                    return siguiente

        def numero_pagina(enlace_url):
            parsed = urlsplit(enlace_url)
            match = re.search(
                r"/(?:page|pagina)[/_-](\d+)(?:/|$)|"
                r"[?&](?:page|pagina|pg|pageno)=(\d+)",
                parsed.path + ("&" + parsed.query if parsed.query else ""), re.I,
            )
            return int(match.group(1) or match.group(2)) if match else None

        pagina_actual = numero_pagina(url_actual) or 1
        objetivo = pagina_actual + 1
        for a in soup.select("a[href]"):
            candidato = valida(a)
            if candidato and numero_pagina(candidato) == objetivo:
                return candidato
        return None

    def _normalizar_url(self, url: str) -> str:
        """Normaliza URLs de variantes móviles o con parámetros de tracking."""
        # webnovel: m.webnovel.com → www.webnovel.com
        url = re.sub(r'https?://m\.webnovel\.com', 'https://www.webnovel.com', url)
        return url

    def _extraer_webnovel(self, url: str, max_paginas: int) -> Optional[Dict]:
        """
        Extrae capítulos de webnovel.com usando su API interna JSON.
        Endpoint: /go/pcm/novel/chapter-list?bookId={id}&pageIndex={n}&pageSize=100
        """
        from urllib.parse import urlparse, unquote

        # Extraer el book ID desde la URL (último segmento numérico)
        # Patrón: /book/{titulo}_{id}  o  /book/{id}
        path = unquote(urlparse(url).path)
        match = re.search(r'_(\d{10,})$|/(\d{10,})', path)
        if not match:
            logger.warning(f"webnovel: no se pudo extraer book ID de {url}")
            return None

        book_id = match.group(1) or match.group(2)

        # Extraer título del libro desde la URL para construir URLs de capítulos
        slug_match = re.search(r'/book/([^/]+)_\d+', path)
        book_slug = slug_match.group(1) if slug_match else "book"

        # Detectar idioma desde la URL (/es/, /pt/, etc.)
        lang_match = re.search(r'webnovel\.com/([a-z]{2})/', url)
        lang = lang_match.group(1) if lang_match else None
        base_chapter_url = f"https://www.webnovel.com/book/{book_slug}_{book_id}"

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
            "Accept": "application/json, */*",
            "Referer": "https://www.webnovel.com/",
            "Cookie": "_csrfToken=dummy",
        }

        todos_capitulos = []
        vistos = set()

        for pagina in range(max_paginas):
            api_url = (
                f"https://www.webnovel.com/go/pcm/novel/chapter-list"
                f"?bookId={book_id}&pageIndex={pagina}&pageSize=100"
            )
            logger.info(f"webnovel API: {api_url}")
            try:
                r = descargar(api_url, headers=headers, timeout=15)
                if r.status_code != 200:
                    logger.warning(f"webnovel API respondió {r.status_code}")
                    break

                data = r.json()
                items = []

                # La respuesta puede estar en data.data.items o con distintas claves
                inner = data.get("data", data)
                if isinstance(inner, dict):
                    for key in ("chapterItems", "items", "chapters", "volumeItems"):
                        if key in inner:
                            raw = inner[key]
                            # volumeItems agrupa capítulos por volumen
                            if isinstance(raw, list) and raw and isinstance(raw[0], dict) and "chapterItems" in raw[0]:
                                for vol in raw:
                                    items.extend(vol.get("chapterItems", []))
                            else:
                                items = raw
                            break
                elif isinstance(inner, list):
                    items = inner

                if not items:
                    logger.info(f"webnovel: sin capítulos en página {pagina}, terminando")
                    break

                nuevos = 0
                for item in items:
                    cap_id = str(item.get("id") or item.get("chapterId") or "")
                    titulo = (
                        item.get("name")
                        or item.get("chapterName")
                        or item.get("title")
                        or f"Capítulo {cap_id}"
                    )
                    if not cap_id or cap_id in vistos:
                        continue
                    vistos.add(cap_id)

                    # Construir URL del capítulo
                    cap_url = f"{base_chapter_url}/{cap_id}"

                    cap_obj = {"titulo": str(titulo)[:120], "url": cap_url}

                    # Detectar capítulo de paga
                    is_locked = item.get("isLocked") or item.get("isVip") or item.get("isPay")
                    if is_locked:
                        cap_obj["es_paga"] = True
                        cap_obj["mensaje"] = "Capítulo premium/VIP de webnovel."

                    todos_capitulos.append(cap_obj)
                    nuevos += 1

                logger.info(f"webnovel: {nuevos} capítulos en página {pagina}")
                if len(items) < 100:
                    # Última página (menos de pageSize resultados). Se usa el
                    # tamaño recibido y no ``nuevos`` porque algunas APIs
                    # repiten elementos entre páginas y eso no debe cortar
                    # capítulos válidos posteriores.
                    break

            except Exception as e:
                logger.warning(f"webnovel API error en página {pagina}: {e}")
                break

        if not todos_capitulos:
            logger.warning("webnovel: API no devolvió capítulos, intentando con Playwright")
            return None  # Fallback al scraper general

        return {
            "total": len(todos_capitulos),
            "capitulos": todos_capitulos,
            "fuente": "webnovel_api",
            "book_id": book_id,
        }

    def _extraer_id_libro(self, url: str) -> Optional[str]:
        """Detecta si la URL contiene un ID de libro numérico (patrón buenovela: _31000746512)."""
        match = re.search(r'_(\d{8,})', url)
        return match.group(1) if match else None

    def _extraer_catalogo_paginado(
        self, url_libro: str, id_libro: str, forzar_pw: bool,
        sitio: SitioAprendido, max_paginas: int
    ) -> list:
        """
        Obtiene capítulos desde la API de catálogo paginado.
        Patrón: https://dominio.com/book_catalog/{id}/{pagina}
        Soporta respuesta JSON y HTML.
        """
        from urllib.parse import urlparse
        parsed = urlparse(url_libro)
        base = f"{parsed.scheme}://{parsed.netloc}"

        caps_catalogo = []
        vistos = set()

        # Se admiten índices de catálogo que comienzan en 0 y en 1. Probar el
        # índice 0 no elimina la secuencia normal: si no existe, se continúa
        # con la página 1.
        for pagina in range(0, max_paginas + 1):
            api_url = f"{base}/book_catalog/{id_libro}/{pagina}"
            logger.info(f"Consultando catálogo paginado: {api_url}")

            try:
                r = descargar(api_url, headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
                    "Accept": "application/json, text/html, */*",
                    "Referer": url_libro,
                }, timeout=15)

                if r.status_code != 200:
                    if pagina == 0:
                        continue
                    break

                content_type = r.headers.get("Content-Type", "")
                if "json" in content_type:
                    data = r.json()

                    def items_json(value):
                        """Acepta respuestas planas y envoltorios JSON anidados."""
                        if isinstance(value, list):
                            resultado = []
                            for elemento in value:
                                if isinstance(elemento, dict) and isinstance(
                                    elemento.get("chapterItems"), list
                                ):
                                    resultado.extend(elemento["chapterItems"])
                                elif isinstance(elemento, dict) and isinstance(
                                    elemento.get("volumeItems"), list
                                ):
                                    for volumen in elemento["volumeItems"]:
                                        resultado.extend(
                                            volumen.get("chapterItems", [])
                                            if isinstance(volumen, dict) else []
                                        )
                                else:
                                    resultado.append(elemento)
                            return resultado
                        if not isinstance(value, dict):
                            return []
                        for key in (
                            "chapterItems", "volumeItems", "chapters", "capitulos", "items",
                            "list", "data", "result", "results", "payload",
                        ):
                            if key in value:
                                encontrados = items_json(value[key])
                                if encontrados:
                                    return encontrados
                        return []

                    items = items_json(data)
                    
                    nuevos = 0
                    for item in items:
                        cap_url = item.get("url") or item.get("link") or item.get("href", "")
                        if cap_url and not cap_url.startswith("http"):
                            cap_url = urljoin(base + "/", cap_url)
                        titulo = item.get("titulo") or item.get("title") or item.get("name", cap_url)
                        if cap_url and cap_url not in vistos:
                            vistos.add(cap_url)
                            caps_catalogo.append({"titulo": str(titulo)[:120], "url": cap_url})
                            nuevos += 1
                    
                    if not items:
                        if pagina == 0:
                            continue
                        break

                else:
                    # Respuesta HTML — parsear con BeautifulSoup
                    html = r.text
                    if not html or len(html) < 200:
                        if pagina == 0:
                            continue
                        break
                    soup_pag = BeautifulSoup(html, "html.parser")
                    caps = self._extraer_capitulos_soup(soup_pag, url_libro, sitio)
                    nuevos = 0
                    for cap in caps:
                        if cap["url"] not in vistos:
                            vistos.add(cap["url"])
                            caps_catalogo.append(cap)
                            nuevos += 1
                    if not caps:
                        if pagina == 0:
                            continue
                        break

            except Exception as e:
                logger.warning(f"Error consultando catálogo página {pagina}: {e}")
                break

        logger.info(f"Catálogo paginado encontró {len(caps_catalogo)} capítulos para libro {id_libro}")
        return caps_catalogo

scraper_inteligente = ScraperInteligente()
