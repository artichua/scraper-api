"""Pruebas opcionales con las fuentes reales, aisladas de la base de producción."""
import os
from unittest import TestCase, skipUnless
from unittest.mock import patch

from app.services.books import ficha
from app.services.search import buscar_todas
from app.services.scraper_service import scraper_inteligente, extraer_texto_dinamico
from app.utils.text_parser import obtener_dominio


@skipUnless(os.getenv("PRUEBA_RED"), "Requiere acceso a catálogos públicos")
class FuentesPublicas(TestCase):
    @patch("app.services.search.catalogo", lambda clave, cargar: cargar())
    def test_busqueda(self):
        datos = buscar_todas("quijote", 1, "todas")
        self.assertEqual(datos["fuentes_fallidas"], [])
        self.assertEqual({l["fuente"] for l in datos["resultados"]},
                         {"gutenberg", "wikisource", "openlibrary", "textos", "ciudadseva"})

    def test_gutenberg(self):
        url = "https://www.gutenberg.org/ebooks/2000.html.images"
        info = ficha(url)
        self.assertIn("Quijote", info["titulo"])
        self.assertEqual(info["idioma"], "es")
        indice = scraper_inteligente.extraer_capitulos(url)
        self.assertGreater(indice["total"], 100)
        cap = indice["capitulos"][6]
        lectura = extraer_texto_dinamico(cap["url"], obtener_dominio(url))
        self.assertEqual(lectura["idioma"], "es")
        self.assertGreater(len(lectura["contenido"]), 500)

    def test_wikisource(self):
        url = "https://es.wikisource.org/wiki/Don_Quijote_de_la_Mancha"
        self.assertIn("Quijote", ficha(url)["titulo"])

    def test_ficha_html(self):
        datos = ficha("https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html")
        self.assertIn("A Light", datos["titulo"])
        self.assertTrue(datos["portada"])
        self.assertTrue(datos["sinopsis"])

    def test_relato_wikisource(self):
        url = "https://es.wikisource.org/wiki/El_almohad%C3%B3n_de_pluma"
        datos = extraer_texto_dinamico(url, obtener_dominio(url))
        self.assertEqual(datos["acceso"], "libre")
        self.assertIn("Alicia", datos["contenido"])
        self.assertEqual(datos["idioma"], "es")
