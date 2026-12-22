import asyncio
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from urllib.parse import urlencode

from app.main import app
from app.core import monitor
from app.utils.network import resolver, descargar, DestinoInvalido


async def consultar(ruta, **params):
    mensajes = []

    async def enviar(mensaje):
        mensajes.append(mensaje)

    tarea = asyncio.create_task(app({"type": "http", "method": "GET", "path": ruta, "headers": [],
               "query_string": urlencode(params).encode()}, None, enviar))
    while not tarea.done():
        await asyncio.sleep(0.01)
    await tarea
    return mensajes[0]["status"], json.loads(mensajes[1]["body"])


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
        _, metricas = await consultar("/metricas")
        self.assertTrue(any(m["ruta"] == "leer" and m["exitos"] for m in metricas))
