import asyncio
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from urllib.parse import urlencode

from app.main import app
from app.core import monitor
from app.utils.network import resolver, descargar, DestinoInvalido


async def consultar(ruta, metodo="GET", datos=None, token=None, admin=None, **params):
    mensajes = []

    async def enviar(mensaje):
        mensajes.append(mensaje)

    async def recibir():
        return {"type": "http.request", "body": json.dumps(datos).encode()}

    headers = [(b"content-type", b"application/json")]
    if admin:
        headers.append((b"x-admin-key", admin.encode()))
    if token:
        headers.append((b"authorization", ("Bearer " + token).encode()))
    tarea = asyncio.create_task(app({"type": "http", "method": metodo, "path": ruta, "headers": headers,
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


class Biblioteca(IsolatedAsyncioTestCase):
    def setUp(self):
        import os
        from tempfile import TemporaryDirectory
        from app.core.accounts import iniciar

        directorio = TemporaryDirectory()
        self.addCleanup(directorio.cleanup)
        entorno = patch.dict(os.environ, LECTURA_DB=directorio.name + "/lectura.sqlite3")
        entorno.start()
        self.addCleanup(entorno.stop)
        iniciar()

    async def test_cuentas(self):
        datos = {"usuario": "lector", "clave": "una clave de prueba"}
        self.assertEqual((await consultar("/biblioteca"))[0], 401)
        self.assertEqual((await consultar("/auth/registro", "POST", datos))[0], 201)
        self.assertEqual((await consultar("/auth/login", "POST", dict(datos, clave="otra contraseña")))[0], 401)
        _, sesion = await consultar("/auth/login", "POST", datos)
        token = sesion["access_token"]
        self.assertEqual((await consultar("/auth/logout", "POST", token=token))[0], 204)
        self.assertEqual((await consultar("/biblioteca", token=token))[0], 401)

    @patch("app.services.books.obtener_html")
    async def test_flujo(self, html):
        html.return_value = """<html lang="es"><script type="application/ld+json">
        {"@type":"Book","name":"La luna","author":{"name":"Sol"},"image":"/foto.jpg",
        "genre":["Fantasía"],"description":"Un viaje"}</script></html>"""
        async def registrar(nombre):
            _, sesion = await consultar("/auth/registro", "POST", {"usuario": nombre, "clave": "clave temporal"})
            return sesion["access_token"]

        token = await registrar("lector")
        otro = await registrar("otro")
        url = "https://1.1.1.1/libro"
        estado, libro = await consultar("/biblioteca", "POST", {"url": url}, token)
        self.assertEqual(estado, 201, libro)
        self.assertEqual(libro["portada"], "https://1.1.1.1/foto.jpg")
        ruta = "/biblioteca/" + str(libro["id"])
        self.assertEqual((await consultar(ruta, token=otro))[0], 404)
        self.assertEqual((await consultar(ruta, "DELETE", token=otro))[0], 404)
        cambio = {"favorito": True, "capitulo": url+"/1", "posicion": 57}
        self.assertEqual((await consultar(ruta, "PATCH", cambio, token))[0], 200)
        _, lista = await consultar("/biblioteca", favoritos=True, q="luna", token=token)
        self.assertEqual(lista[0]["posicion"], 57)
        _, resultados = await consultar("/buscar", fuente="biblioteca", q="sol", token=token)
        self.assertEqual(resultados["total"], 1)
        with patch("app.api.library.scraper_inteligente.extraer_capitulos") as indice:
            caps = [{"url": url+"/1", "titulo": "Inicio"}]
            indice.return_value = {"total": 1, "capitulos": caps}
            async def revisar():
                return (await consultar(ruta+"/actualizar", "POST", token=token))[1]["nuevos"]
            self.assertEqual(await revisar(), [])
            caps.append({"url": url+"/2", "titulo": "Final"})
            self.assertEqual(await revisar(), caps[1:])
            self.assertEqual(await revisar(), [])
        with patch("app.services.scraper_service.obtener_html", return_value="<article>"+"Texto. "*60+"</article>"):
            _, datos = await consultar("/descargar", url=url+"/1", token=token)
            self.assertIn("Texto", datos["contenido"])
        self.assertEqual((await consultar(ruta, "DELETE", token=token))[0], 204)
        self.assertEqual((await consultar("/biblioteca", token=token))[1], [])

    @patch("app.services.books.descargar")
    def test_busqueda_gutenberg(self, descarga):
        from app.services.books import buscar_publicos
        descarga.return_value.status_code = 200
        descarga.return_value.json.return_value = {"results": [
            {"title": "Don Quijote", "authors": [{"name": "Cervantes"}],
             "formats": {"text/html": "https://www.gutenberg.org/ebooks/2000.html.images"}}]}
        datos = buscar_publicos("https://gutendex.com/books/?search=quijote")
        self.assertEqual(datos["resultados"][0]["autor"], "Cervantes")
