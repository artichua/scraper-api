from app.utils.cache import Cache
from concurrent.futures import ThreadPoolExecutor
from app.utils.network import descargar, DestinoInvalido, AGENTE
import logging

logger = logging.getLogger("scraper-inteligente")

HEADERS_NAVEGADOR = {
    "User-Agent": AGENTE,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-MX,es;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
}


_executor = ThreadPoolExecutor(max_workers=1)
_motor = _browser = None
_cache_html = Cache(32, 60)


def _recurso(route):
    req = route.request
    if req.method != "GET" or req.resource_type not in {"document", "script", "stylesheet", "xhr", "fetch"}:
        return route.abort()
    try:
        r = descargar(req.url, HEADERS_NAVEGADOR, timeout=6, seguir=False)
        headers = {k: v for k, v in r.headers.items() if k.lower() in {
            "content-type", "location", "access-control-allow-origin", "content-security-policy"
        }}
        route.fulfill(status=r.status_code, headers=headers, body=r.content)
    except Exception:
        route.abort()


def _renderizar(url):
    global _motor, _browser
    from playwright.sync_api import sync_playwright
    if _motor is None:
        _motor = sync_playwright().start()
    if not _browser or not _browser.is_connected():
        # Bloquear conexiones directas que no pasen por el interceptor.
        _browser = _motor.chromium.launch(proxy={"server": "http://127.0.0.1:1"},
                                          args=["--proxy-bypass-list=<-loopback>"])
    contexto = _browser.new_context(locale="es-MX", service_workers="block")
    try:
        contexto.route("**/*", _recurso)
        contexto.route_web_socket("**/*", lambda ws: ws.close())
        page = contexto.new_page()
        respuesta = page.goto(url, wait_until="domcontentloaded", timeout=30000)
        if not respuesta or not respuesta.ok:
            return ""
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(1500)
        return page.content()
    finally:
        contexto.close()


def _cerrar():
    global _motor, _browser
    if _motor:
        _motor.stop()
        _motor = _browser = None


def cerrar_navegador():
    _executor.submit(_cerrar).result()


def obtener_html(url: str, forzar_playwright: bool = False, sitio: str = "") -> str:
    return _cache_html.obtener((url, forzar_playwright), lambda: _cargar(url, forzar_playwright),
                               lambda html: bool(html) and len(html) <= 500_000)


def _cargar(url, forzar_playwright):
    html = ""
    if not forzar_playwright:
        try:
            r = descargar(url, HEADERS_NAVEGADOR)
            if r.status_code in (404, 410, 429):
                return ""
            if r.status_code == 200 and len(r.content) > 5000:
                html = r.text
        except DestinoInvalido:
            raise
        except Exception:
            logger.warning("No se pudo descargar el HTML")
    if not html:
        html = _executor.submit(_renderizar, url).result()
    return html
