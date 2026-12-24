import asyncio
from collections import OrderedDict
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from urllib.parse import urlencode

from app.main import app
from app.core import monitor
from app.utils.network import resolver, descargar, DestinoInvalido


async def consultar(ruta, admin=None, body=None, key=None, **params):
    mensajes = []

    async def enviar(mensaje):
        mensajes.append(mensaje)

    async def recibir():
        return {"type": "http.request", "body": json.dumps(body).encode() if body is not None else b""}

    headers = [(b"content-type", b"application/json")]
    if key:
        headers.append((b"x-api-key", key.encode()))
    if admin:
        headers.append((b"x-admin-key", admin.encode()))
    tarea = asyncio.create_task(app({"type": "http", "method": "POST" if body is not None else "GET", "path": ruta, "headers": headers,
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
        respuesta.status = 302
        respuesta.headers = {"Location": "http://127.0.0.1/"}
        with self.assertRaises(DestinoInvalido):
            descargar("http://1.1.1.1/", {})
        pool.assert_called_once_with("1.1.1.1")

    async def test_limites(self):
        for parametros in ({"max_paginas": 101}, {"max_textos": 0}):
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

    @patch("app.services.scraper_service.obtener_html")
    async def test_lectura_de_comic_con_imagenes(self, html):
        html.return_value = """
        <div class="chapter-images">
          <img data-src="/pagina-01.jpg" alt="Página 1">
          <img data-src="/pagina-02.jpg" alt="Página 2">
        </div>
        """
        estado, datos = await consultar("/leer", url="https://1.1.1.1/comic/1")
        self.assertEqual((estado, datos["acceso"]), (200, "libre"))
        self.assertEqual(datos["imagenes"], [
            "https://1.1.1.1/pagina-01.jpg",
            "https://1.1.1.1/pagina-02.jpg",
        ])

    def test_contrato_extractor(self):
        rutas = app.openapi()["paths"]
        self.assertEqual(set(rutas), {"/", "/buscar", "/buscar/pagina", "/novela", "/capitulos/inteligente",
                                     "/actualizaciones", "/leer", "/debug", "/metricas", "/conocimiento",
                                     "/health", "/fuentes", "/fuentes/estado", "/alternativas", "/validar",
                                     "/capitulo/imagenes", "/capitulos/lote", "/trabajos", "/trabajos/{clave}"})
        for nombre, ruta in rutas.items():
            self.assertEqual(set(ruta), {"post"} if nombre in {"/capitulos/lote", "/trabajos"} else {"get"})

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
    @patch("app.services.search.catalogo", lambda k, cargar: cargar())
    @patch("app.services.books.descargar")
    async def test_busqueda_publica(self, descarga, dns):
        descarga.return_value.status_code = 200
        descarga.return_value.json.return_value = {"results": [
            {"title": "Don Quijote", "authors": [{"name": "Cervantes"}],
             "formats": {"text/html": "https://www.gutenberg.org/ebooks/2000.html.images"}}]}
        estado, datos = await consultar("/buscar", q="quijote simulado", fuente="gutenberg")
        self.assertEqual(estado, 200)
        self.assertEqual(datos["resultados"][0]["autor"], "Cervantes")

    @patch("app.services.search.obtener_html")
    async def test_busqueda_en_catalogo_proporcionado(self, html):
        html.return_value = """
        <main>
          <article class="book-card">
            <a href="/obra/luna"><h2>La luna de invierno</h2><img src="/luna.jpg"></a>
            <p class="sinopsis">Una historia de magia y nieve.</p>
          </article>
          <article class="book-card"><a href="/obra/sol">El sol rojo</a></article>
          <a href="/obra/luna/capitulo-1">Capítulo 1</a>
        </main>
        """
        estado, datos = await consultar(
            "/buscar/pagina", url="https://1.1.1.1/catalogo", q="invierno"
        )
        self.assertEqual(estado, 200)
        self.assertEqual(datos["total"], 1)
        self.assertEqual(datos["resultados"][0]["titulo"], "La luna de invierno")
        self.assertEqual(datos["resultados"][0]["portada"], "https://1.1.1.1/luna.jpg")
        self.assertIn("magia", datos["resultados"][0]["sinopsis"])

    @patch("app.api.endpoints.scraper_inteligente.extraer_capitulos")
    async def test_actualizaciones(self, indice):
        indice.return_value = {"capitulos": [{"numero": 1}, {"numero": 2.5}, {"titulo": "Extra"}]}
        estado, datos = await consultar("/actualizaciones", url="https://1.1.1.1/obra", ultimo_capitulo=2)
        self.assertEqual(estado, 200)
        self.assertEqual(datos["total_nuevos"], 1)
        self.assertEqual(datos["sin_numero"], 1)
        indice.return_value = {"capitulos": [{"titulo": "Extra"}]}
        _, datos = await consultar("/actualizaciones", url="https://1.1.1.1/obra", ultimo_capitulo=2)
        self.assertIsNone(datos["hay_nuevos"])

    @patch("app.services.scraper_service.obtener_html")
    async def test_rafaga_api(self, html):
        import time
        html.side_effect = lambda *a, **kw: time.sleep(0.25) or "<article>" + "El sol brillaba. " * 32 + "</article>"
        resultados = await asyncio.gather(*(consultar("/leer", url="https://1.1.1.1/obra/1") for _ in range(16)))
        self.assertTrue(all(estado == 200 and datos["acceso"] == "libre" for estado, datos in resultados))
        html.assert_called_once()

    async def test_acceso(self):
        with patch.dict("os.environ", API_KEY="abc"):
            self.assertEqual((await consultar("/api/v1/health"))[0], 200)
            self.assertEqual((await consultar("/fuentes"))[0], 401)
            estado, datos = await consultar("/api/v1/fuentes", key="abc")
            self.assertEqual(estado, 200)
            self.assertEqual(len(datos), 5)
        with patch("app.core.access._clientes", OrderedDict()), patch("app.core.access._LIMITE", 1):
            self.assertEqual((await consultar("/fuentes"))[0], 200)
            self.assertEqual((await consultar("/fuentes"))[0], 429)

    async def test_modo_publico_limitado(self):
        with patch.dict("os.environ", API_KEY="abc", PUBLIC_APP="true"):
            self.assertEqual((await consultar("/fuentes"))[0], 200)

    @patch("app.services.scraper_service.obtener_html")
    async def test_estructurado(self, cargar):
        cargar.return_value = ('<article><h2>El bosque</h2><p>Un <em>día</em> de lluvia. ' +
                               'En el bosque sonaban las gotas. ' * 10 +
                               '</p><img src="/foto.jpg"><img src="javascript:alert(1)"></article>')
        url = "https://1.1.1.1/obra"
        _, datos = await consultar("/leer", url=url)
        self.assertIn("Un día de lluvia.", datos["contenido"])
        self.assertIn("cursiva", datos["bloques"][1]["fragmentos"][1]["estilos"])
        _, fotos = await consultar("/capitulo/imagenes", url=url)
        self.assertEqual(fotos["imagenes"], ["https://1.1.1.1/foto.jpg"])

    @patch("app.services.scraper_service.obtener_html")
    async def test_lotes(self, cargar):
        cargar.return_value = "<article>" + "Una mañana de otoño. " * 20 + "</article>"
        url = "https://1.1.1.1/obra"
        lote = {"urls": [url, url, "http://127.0.0.1/"]}
        estado, datos = await consultar("/capitulos/lote", body=lote)
        self.assertEqual(estado, 200)
        self.assertEqual(datos["total"], 2)
        self.assertEqual(datos["resultados"][0]["acceso"], "libre")
        self.assertEqual(datos["resultados"][1]["codigo"], 422)
        self.assertEqual((await consultar("/capitulos/lote", body={"urls": [url]*11}))[0], 422)
        estado, ticket = await consultar("/trabajos", body=lote)
        self.assertEqual(estado, 202)
        for _ in range(50):
            _, trabajo = await consultar("/trabajos/" + ticket["id"])
            if trabajo["estado"] == "completado":
                break
        self.assertEqual(trabajo["resultado"], datos)
