import os
from unittest import TestCase, skipUnless
from unittest.mock import patch
from requests import Response

from app.utils import browser


class Navegador(TestCase):
    def tearDown(self):
        browser._cache_html.datos.clear()

    @patch("app.utils.browser.descargar")
    def test_cache(self, descarga):
        r = Response()
        r.status_code = 200
        r._content = b"<html>" + b"x" * 5100
        descarga.return_value = r
        for _ in range(2):
            self.assertTrue(browser.obtener_html("https://example.org/"))
        descarga.assert_called_once()

    @skipUnless(os.getenv("PRUEBA_CHROMIUM"), "Requiere Chromium")
    @patch("app.utils.browser.descargar")
    def test_chromium(self, descarga):
        self.addCleanup(browser.cerrar_navegador)
        r = Response()
        r.status_code = 200
        r.headers = {"Content-Type": "text/html"}
        r._content = b'<body><script>document.body.innerText=localStorage.x||"listo";localStorage.x="previo"</script>'
        descarga.return_value = r
        for i in range(2):
            html = browser.obtener_html(f"https://example.org/{i}", True)
            self.assertIn("<body>listo</body>", html)
            if i == 0:
                primero = browser._browser
            else:
                self.assertIs(browser._browser, primero)
