from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup

from app.core.knowledge import BaseConocimiento, SitioAprendido
from app.services.scraper_service import ScraperInteligente
from app.utils.text_parser import obtener_dominio


class PruebasScraper(TestCase):
    def setUp(self):
        carpeta = TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.archivo = Path(carpeta.name) / "datos" / "sitios.sqlite3"
        self.base = BaseConocimiento(self.archivo)
        self.scraper = ScraperInteligente()
        for modulo in ("scraper_service", "detector_service"):
            cambio = patch(f"app.services.{modulo}.conocimiento", self.base)
            cambio.start()
            self.addCleanup(cambio.stop)

    def test_dominio_con_w(self):
        self.assertEqual(obtener_dominio("https://www.webnovel.com/a"), "webnovel.com")

    @patch("app.services.scraper_service.obtener_html", return_value="<main>Vacío</main>")
    def test_sin_capitulos(self, descarga):
        resultado = self.scraper.extraer_capitulos("https://example.org/libro", 1)
        descarga.assert_called_once()
        self.assertEqual(resultado["confianza"], 0)
        sitio = BaseConocimiento(self.archivo).obtener("example.org")
        self.assertEqual((sitio.veces_usado, sitio.veces_exitoso), (1, 0))

    @patch("app.services.scraper_service.obtener_html", return_value="<main></main>")
    def test_paginacion_circular(self, descarga):
        url = "https://example.org/libro"
        with patch.object(self.scraper, "_obtener_siguiente_pagina", return_value=url), \
             patch.object(self.scraper, "_extraer_capitulos_soup", return_value=[{"url": url + "/1"}]):
            resultado = self.scraper._extraer_con_conocimiento(url, SitioAprendido("example.org"), 5)
        descarga.assert_called_once()
        self.assertEqual(resultado["confianza"], 1)

    def test_escrituras_concurrentes(self):
        sitio = SitioAprendido("example.org")
        with ThreadPoolExecutor(4) as grupo:
            list(grupo.map(lambda ok: self.base.registrar_resultado(sitio, ok), [True, False] * 5))
        guardado = BaseConocimiento(self.archivo).obtener(sitio.dominio)
        self.assertEqual((guardado.veces_usado, guardado.veces_exitoso), (10, 5))

    def test_fallo_de_guardado_conserva_archivo(self):
        sitio = SitioAprendido("example.org")
        self.base.registrar_resultado(sitio, True)
        anterior = self.archivo.read_bytes()
        with patch("app.core.knowledge.json.dumps", side_effect=ValueError), self.assertRaises(ValueError):
            self.base.registrar_resultado(sitio, False)
        self.assertEqual(self.archivo.read_bytes(), anterior)
        self.assertEqual(self.base.obtener(sitio.dominio).veces_usado, 1)

    def test_importar_json(self):
        anterior = self.archivo.parent / "sitios.json"
        anterior.write_text('{"example.org":{"dominio":"example.org","veces_usado":7}}')
        with patch.dict("os.environ", CONOCIMIENTO_PATH=str(anterior), CONOCIMIENTO_DB=str(self.archivo)):
            base = BaseConocimiento()
            sitio = base.obtener("example.org")
            self.assertEqual(sitio.veces_usado, 7)
            base.registrar_resultado(sitio, True)
            self.assertEqual(BaseConocimiento().obtener("example.org").veces_usado, 8)

    @patch("app.services.scraper_service.obtener_html")
    def test_indice_y_texto(self, descarga):
        descarga.side_effect = [
            '<main><a href="/chapter-1">Capítulo 1</a><a href="/chapter-1">Capítulo 1</a></main>',
            "<article>" + "Un capítulo de ejemplo. " * 25 + "</article>",
        ]
        datos = self.scraper.extraer_capitulos("https://example.org/libro", 1, True, 1)
        self.assertEqual(datos["total"], 1)
        self.assertEqual(datos["capitulos"][0]["url"], "https://example.org/chapter-1")
        self.assertIn("Un capítulo", datos["capitulos"][0]["contenido"])

    @patch("app.services.gutenberg.obtener_html")
    def test_gutenberg(self, descarga):
        descarga.return_value = """<a href="#uno">Primero</a><a href="#dos">Segundo</a>
        <h2 id="uno">Uno</h2><p>Texto uno</p><h2 id="dos">Dos</h2><p>Texto dos</p>"""
        datos = self.scraper.extraer_capitulos("https://www.gutenberg.org/ebooks/1.html.images", 1, True, 2)
        self.assertEqual([c["contenido"] for c in datos["capitulos"]], ["Texto uno", "Texto dos"])
        descarga.assert_called_once()

    @patch("app.services.scraper_service.obtener_html")
    def test_reaprender_rutas(self, descarga):
        sitio = SitioAprendido("example.org", patron_url_capitulo="/antigua/")
        self.base.registrar_resultado(sitio, True, aprendido=True)
        descarga.return_value = '<a href="/nueva/1">Capítulo 1</a><a href="/nueva/2">Capítulo 2</a>'
        resultado = self.scraper.extraer_capitulos("https://example.org/libro", 1)
        self.assertEqual(resultado["total"], 2)
        actualizado = self.base.obtener("example.org")
        self.assertIn("/nueva/", actualizado.patron_url_capitulo)
        self.assertEqual(actualizado.veces_usado, 2)
        descarga.assert_called_once()

    @patch("app.services.scraper_service.obtener_html")
    def test_recoge_paginas_numeradas_y_enlaces_con_span(self, descarga):
        pagina_uno = """
        <div class="chapter-list">
          <a href="/c/1">1</a><a href="/c/2">2</a>
        </div>
        <div class="pagination"><a href="/libro?page=2"><span>2</span></a></div>
        """
        pagina_dos = """
        <div class="chapter-list">
          <a href="/c/3">3</a><a href="/c/4">4</a>
        </div>
        """
        descarga.return_value = pagina_dos
        resultado = self.scraper._extraer_con_conocimiento(
            "https://example.org/libro", SitioAprendido("example.org"), 3,
            html_inicial=pagina_uno,
        )
        self.assertEqual(resultado["total"], 4)
        self.assertEqual([c["url"] for c in resultado["capitulos"]], [
            "https://example.org/c/1", "https://example.org/c/2",
            "https://example.org/c/3", "https://example.org/c/4",
        ])
        descarga.assert_called_once()

    @patch("app.services.scraper_service.obtener_html")
    def test_no_se_detiene_si_una_pagina_repite_capitulos(self, descarga):
        pagina_uno = """
        <div class="chapter-list"><a href="/c/1">Capítulo 1</a></div>
        <a class="next-page" href="/libro?page=2">Siguiente página</a>
        """
        pagina_dos = """
        <div class="chapter-list"><a href="/c/1">Capítulo 1</a></div>
        <a class="next-page" href="/libro?page=3">Siguiente página</a>
        """
        pagina_tres = """
        <div class="chapter-list"><a href="/c/2">Capítulo 2</a></div>
        """
        descarga.side_effect = [pagina_dos, pagina_tres]
        resultado = self.scraper._extraer_con_conocimiento(
            "https://example.org/libro", SitioAprendido("example.org"), 4,
            html_inicial=pagina_uno,
        )
        self.assertEqual([c["url"] for c in resultado["capitulos"]], [
            "https://example.org/c/1", "https://example.org/c/2",
        ])
        self.assertEqual(descarga.call_count, 2)

    def test_siguiente_pagina_con_texto_dentro_de_span(self):
        soup = BeautifulSoup(
            '<a href="/lista/2"><span>Siguiente</span></a>', "html.parser"
        )
        siguiente = self.scraper._obtener_siguiente_pagina(
            soup, "https://example.org/lista/1", SitioAprendido("example.org")
        )
        self.assertEqual(siguiente, "https://example.org/lista/2")

    def test_paginacion_lazy_con_data_url_y_capitulos_data_href(self):
        pagina_uno = """
        <div class="chapter-list">
          <div data-href="/c/1">Capítulo 1</div>
          <div data-url="/c/2">Capítulo 2</div>
        </div>
        <button class="next-page" data-next-url="/libro?page=2">Siguiente</button>
        """
        pagina_dos = """
        <div class="chapter-list"><a href="/c/3">Capítulo 3</a></div>
        """
        with patch("app.services.scraper_service.obtener_html", return_value=pagina_dos) as descarga:
            resultado = self.scraper._extraer_con_conocimiento(
                "https://example.org/libro", SitioAprendido("example.org"), 3,
                html_inicial=pagina_uno,
            )
        self.assertEqual(resultado["total"], 3)
        self.assertEqual([c["url"] for c in resultado["capitulos"]], [
            "https://example.org/c/1", "https://example.org/c/2",
            "https://example.org/c/3",
        ])
        descarga.assert_called_once()
