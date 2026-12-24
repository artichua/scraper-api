from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import sleep
from unittest import TestCase
from unittest.mock import Mock, patch

from app.services.books import ficha
from app.services.chapters import organizar
from app.services.search import buscar_todas
from app.services.reading import leer_paginas
from app.utils.cache import Cache
from app.utils.language import idioma


class Extraccion(TestCase):
    def test_orden_y_duplicados(self):
        def cap(n, ruta):
            return {"titulo": f"Capítulo {n}", "url": "https://example.org/" + ruta}
        datos = organizar({"capitulos": [cap("IV", "4"), cap("I", "1"), cap("1", "1?utm_medium=a"),
                                          cap("2.5", "2b"), cap("1", "otro")]})
        self.assertEqual([c["numero"] for c in datos["capitulos"]], [1, 1, 2.5, 4])
        self.assertEqual(datos["duplicados"], 1)
        self.assertEqual(datos["numeros_repetidos"], [{"numero": 1, "volumen": None}])
        self.assertEqual(datos["posibles_faltantes"], [{"volumen": None, "desde": 2, "hasta": 3}])

    def test_volumenes(self):
        caps = [{"url": f"https://example.org/{v}/{n}", "titulo": f"Vol. {v} Chapter {n}"}
                for v, n in [(2, 1), (1, 10), (1, 9)]]
        datos = organizar({"capitulos": caps})
        self.assertEqual(datos["posibles_faltantes"], [])
        self.assertEqual([c["numero"] for c in datos["capitulos"]], [9, 10, 1])

    def test_paginas(self):
        def parte(t, href):
            return f'<article>{t * 25}</article><a rel="next" href="{href}">Next</a>'
        cargar = Mock(side_effect=[parte("Inicio ", "?page=2"), parte("Final ", "/chapter-2")])
        datos = leer_paginas("https://example.org/chapter-1", cargar, 5)
        self.assertEqual(datos["paginas"], 2)
        self.assertIn("Final", datos["contenido"])
        self.assertFalse(datos["parcial"])
        self.assertEqual(cargar.call_count, 2)

    def test_limite_y_origen(self):
        for url, parcial in [("?page=2", True), ("https://otro.org/c?page=2", False)]:
            cargar = Mock(return_value="<article>"+"Texto. "*30+f'</article><a href="{url}">Siguiente</a>')
            datos = leer_paginas("https://example.org/c", cargar, 1)
            self.assertEqual(datos["parcial"], parcial)
            cargar.assert_called_once()

    def test_idiomas(self):
        self.assertEqual(idioma("Un pequeño pueblo de las montañas se despertaba mientras el sol aparecía detrás del bosque."), "es")
        self.assertEqual(idioma("The children were playing in the garden while their parents prepared dinner in the kitchen."), "en")
        self.assertIsNone(idioma("Texto corto"))

    @patch("app.services.books.obtener_html")
    def test_ficha(self, html):
        html.return_value = """<script type="application/ld+json">{"@graph":[
        {"@type":["Book","Product"],"name":"Libro","isbn":"123","publisher":{"name":"Ejemplo"},
         "datePublished":"2020","inLanguage":{"alternateName":"es-MX"}}
        ]}</script><div class="cover"><img data-src="/imagen"></div>"""
        datos = ficha("https://example.org")
        self.assertEqual(datos["portada"], "https://example.org/imagen")
        self.assertEqual(datos["idioma"], "es")
        self.assertEqual(datos["editorial"], "Ejemplo")
        self.assertEqual(datos["isbn"], "123")

    @patch("app.services.search._fuente")
    def test_busqueda_parcial(self, fuente):
        def consultar(nombre, q, pagina):
            if nombre == "gutenberg":
                raise TimeoutError()
            return [{"titulo": "Libro", "url": "https://" + nombre + ".org"}]
        fuente.side_effect = consultar
        datos = buscar_todas("Libro", 1, "todas")
        self.assertEqual(datos["total"], 4)
        self.assertEqual(datos["fuentes_fallidas"], ["gutenberg"])

    def test_rafaga(self):
        cache = Cache(2, 60)
        inicio = Barrier(16)
        cargar = Mock(side_effect=lambda: sleep(0.04) or "texto")

        def pedir(_):
            inicio.wait(timeout=4)
            return cache.obtener("libro", cargar)
        with ThreadPoolExecutor(16) as pool:
            self.assertEqual(list(pool.map(pedir, range(16))), ["texto"] * 16)
        cargar.assert_called_once()

    def test_contenedor_vacio(self):
        html = '<div class="mw-parser-output"></div><div class="mw-parser-output">' + "Texto real. " * 20 + "</div>"
        datos = leer_paginas("https://example.org/obra", lambda _: html, 1)
        self.assertEqual(datos["acceso"], "libre")
        self.assertIn("Texto real", datos["contenido"])

    def test_quita_navegacion_indice_y_comentarios_del_capitulo(self):
        html = """
        <article class="entry-content">
          <div class="chapter-index">Índice anterior · Capítulo 3 · Siguiente</div>
          <p>La protagonista abrió la puerta y entró en la casa. La lluvia golpeaba las ventanas mientras buscaba una luz en el pasillo.</p>
          <div id="comments"><p>Deja un comentario</p><p>Este sitio está genial</p></div>
          <div class="share-social">Compartir en redes</div>
          <p><a href="/previous">Capítulo anterior</a> ·
             <a href="/next">Siguiente capítulo</a></p>
        </article>
        """
        datos = leer_paginas("https://example.org/capitulo-4", lambda _: html, 1)
        self.assertEqual(datos["acceso"], "libre")
        self.assertEqual(datos["contenido"],
                         "La protagonista abrió la puerta y entró en la casa. La lluvia golpeaba las ventanas mientras buscaba una luz en el pasillo.")
        self.assertNotIn("comentario", datos["contenido"].lower())
        self.assertNotIn("índice", datos["contenido"].lower())

    def test_no_borra_body_por_clase_editable(self):
        html = """
        <html class="vector-feature-language-in-header-enabled">
        <body class="mediawiki mw-editable">
          <main><article class="mw-parser-output">
            <p>La protagonista cruzó el bosque y encontró la casa. La noche estaba tranquila y el camino seguía entre los árboles.</p>
          </article></main>
        </body>
        </html>
        """
        datos = leer_paginas("https://example.org/capitulo", lambda _: html, 1)
        self.assertEqual(datos["acceso"], "libre")
        self.assertIn("cruzó el bosque", datos["contenido"])
