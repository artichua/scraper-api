from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import sleep
from unittest import TestCase
from unittest.mock import Mock, patch

from requests import Response

from app.core.catalog_cache import catalogo
from app.services.books import ficha
from app.services.search import buscar_todas
from app.utils.network import descargar


class Proveedores(TestCase):
    @patch("app.services.search._fuente")
    def test_titulos(self, fuente):
        def consultar(nombre, *_):
            return [{"titulo": "El Árbol" if nombre == "textos" else "EL  ARBOL",
                     "url": f"https://{nombre}.org/obra"}]
        fuente.side_effect = consultar
        datos = buscar_todas("el arbol", 1, "todas")
        self.assertEqual(len(datos["grupos"]), 1)
        self.assertEqual(len(datos["grupos"][0]["indices"]), 5)

    @patch("app.services.books.obtener_html", return_value='<h1>Ejemplo</h1><span class="estado">Finalizada</span>')
    def test_finalizada(self, _):
        self.assertTrue(ficha("https://example.org")["finalizada"])

    def test_cache_sqlite(self):
        cargar = Mock(return_value=[{"titulo": "Ejemplo"}])
        with TemporaryDirectory() as d, patch("app.core.catalog_cache.conocimiento") as base:
            base.archivo = Path(d) / "cache.db"
            self.assertEqual(catalogo(("uno", "texto", 1), cargar), catalogo(("uno", "texto", 1), cargar))
            cargar.assert_called_once()

    @patch("app.utils.network.sleep")
    @patch("app.utils.network._peticion")
    def test_reintentos(self, peticion, espera):
        for codigo, intentos in ((503, 2), (429, 1), (403, 1)):
            respuesta = Response()
            respuesta.status_code = codigo
            peticion.reset_mock()
            peticion.return_value = respuesta
            descargar("https://1.1.1.1", {})
            self.assertEqual(peticion.call_count, intentos)

    def test_concurrencia_origen(self):
        lock = Lock()
        activas = maximo = 0

        def servir(*args):
            nonlocal activas, maximo
            with lock:
                activas += 1
                maximo = max(maximo, activas)
            sleep(0.03)
            with lock:
                activas -= 1
            respuesta = Response()
            respuesta.status_code = 200
            return respuesta

        with patch("app.utils.network._peticion", servir), ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda i: descargar(f"https://1.1.1.1/{i}", {}), range(8)))
        self.assertLessEqual(maximo, 2)
