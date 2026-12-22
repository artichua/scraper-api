import asyncio
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from urllib.parse import urlencode

from app.main import app
from app.core import monitor
from app.utils.network import resolver, descargar, DestinoInvalido


async def consultar(ruta, admin=None, **params):
    mensajes = []

    async def enviar(mensaje):
        mensajes.append(mensaje)

    async def recibir():
        return {"type": "http.request", "body": b""}

    headers = [(b"content-type", b"application/json")]
    if admin:
        headers.append((b"x-admin-key", admin.encode()))
    tarea = asyncio.create_task(app({"type": "http", "method": "GET", "path": ruta, "headers": headers,
               "query_string": urlencode(params).encode()}, recibir, enviar))
    while not tarea.done():
        await asyncio.sleep(0.01)
    await tarea
    return mensajes[0]["status"], json.loads(mensajes[1]["body"] or b"null")


class Api(IsolatedAsyncioTestCase):
    async def test_destinos_invalidos(self):
        for url in ("file:///etc", "http://127.0.0.1", "http://[::1]", "https://[", "http://10.0.0.2"):
            estado, _ = await consultar("/leer", url=url)
            self.assertEqual(estado, 422, url)

    @patch("app.utils.network.socket.getaddrinfo")
    def test_dns_mixto(self, dns):
        dns.return_value = [(0, 0, 0, "", (ip, 443)) for ip in ("1.1.1.1", "192.168.1.2")]
        with self.assertRaises(DestinoInvalido):
            resolver("https://example.org/")

    @patch("app.utils.network.urllib3.HTTPConnectionPool")
    def test_redireccion(self, pool):
        respuesta = pool.return_value.urlopen.return_value.__enter__.return_value
        respuesta.get_redirect_location.return_value = "http://127.0.0.1/"
        with self.assertRaises(DestinoInvalido):
            descargar("http://1.1.1.1/", {})
        pool.assert_called_once_with("1.1.1.1")

    async def test_limites(self):
        for parametros in ({"max_paginas": 21}, {"max_textos": 0}):
            estado, _ = await consultar("/capitulos/inteligente", url="https://example.org", **parametros)
            self.assertEqual(estado, 422)
        with patch.object(monitor._cupos, "acquire", return_value=False):
            estado, _ = await consultar("/leer", url="https://example.org/")
            self.assertEqual(estado, 429)

    @patch("app.services.scraper_service.obtener_html")
    async def test_lectura(self, html):
        html.return_value = "<article><p>" + "Una tarde de verano. " * 30 + "</p></article>"
        estado, datos = await consultar("/leer", url="https://1.1.1.1/capitulo")
        self.assertEqual((estado, datos["acceso"]), (200, "libre"))
        self.assertIn("Una tarde", datos["contenido"])
        with patch.dict("os.environ", ADMIN_KEY="prueba"):
            self.assertEqual((await consultar("/metricas"))[0], 403)
            _, metricas = await consultar("/metricas", admin="prueba")
        self.assertTrue(any(m["ruta"] == "leer" and m["exitos"] for m in metricas))

    def test_contrato_extractor(self):
        rutas = app.openapi()["paths"]
        self.assertEqual(set(rutas), {"/", "/buscar", "/novela", "/capitulos/inteligente",
                                     "/leer", "/debug", "/metricas", "/conocimiento"})
        self.assertTrue(all(set(ruta) == {"get"} for ruta in rutas.values()))

    @patch("app.services.books.obtener_html")
    async def test_ficha_publica(self, html):
        html.return_value = """<script type="application/ld+json">
        {"@type":"Book","name":"La luna","author":{"name":"Sol"},"image":"/foto.jpg"}
        </script>"""
        estado, ficha = await consultar("/novela", url="https://1.1.1.1/libro")
        self.assertEqual(estado, 200)
        self.assertEqual(ficha["autor"], "Sol")
        self.assertEqual(ficha["portada"], "https://1.1.1.1/foto.jpg")

    @patch("app.utils.network.socket.getaddrinfo", return_value=[(0, 0, 0, "", ("1.1.1.1", 443))])
    @patch("app.services.books.descargar")
    async def test_busqueda_publica(self, descarga, dns):
        descarga.return_value.status_code = 200
        descarga.return_value.json.return_value = {"results": [
            {"title": "Don Quijote", "authors": [{"name": "Cervantes"}],
             "formats": {"text/html": "https://www.gutenberg.org/ebooks/2000.html.images"}}]}
        estado, datos = await consultar("/buscar", q="quijote")
        self.assertEqual(estado, 200)
        self.assertEqual(datos["resultados"][0]["autor"], "Cervantes")
