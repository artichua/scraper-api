# AI Scraper API

![python](https://img.shields.io/badge/python-3.11+-blue?style=flat-square&logo=python&logoColor=white)
![fastapi](https://img.shields.io/badge/FastAPI-0.100+-teal?style=flat-square&logo=fastapi&logoColor=white)
![playwright](https://img.shields.io/badge/Playwright-enabled-orange?style=flat-square&logo=playwright&logoColor=white)
![license](https://img.shields.io/badge/licencia-personal%2Feducativo-lightgrey?style=flat-square)

> API inteligente para extracción de capítulos y contenido de novelas web.
> Aprende automáticamente la estructura de cada sitio y mejora con el tiempo.

---

## ✨ Características

-  **Aprendizaje automático de sitios** — detecta selectores CSS, patrones de URL y tipo de paginación sin configuración manual
- **Soporte multi-sitio** — busca patrones comunes en sitios de novelas en español e inglés
- **Renderizado JavaScript** con Chromium en contextos aislados
-  **Detección de capítulos de pago** — identifica capítulos premium/VIP antes de intentar leerlos
-  **Extracción de texto** — obtiene el contenido completo de cada capítulo con heurísticas de densidad de texto
- **Base de conocimiento persistente** — guarda lo aprendido en SQLite para visitas futuras

---

##  Sitios con soporte especializado

| Sitio | Método | Notas |
|-------|--------|-------|
| **buenovela.com** | API `/book_catalog/{id}/{pag}` + HTML | Paginación automática del catálogo completo |
| **webnovel.com** | API JSON `/go/pcm/novel/chapter-list` | Detecta capítulos VIP, normaliza URLs móviles |
| **m.webnovel.com** | Redirigido a desktop automáticamente | URLs móviles soportadas |
| Cualquier otro sitio | Heurísticas + Playwright fallback | Aprende la estructura en el primer acceso |

---

## Inicio rápido

### Requisitos

- Python 3.11+
- Chromium (para Playwright)

### Instalación local

```bash
# Clonar el repositorio
git clone https://github.com/artichua/scraper-api.git
cd scraper-api

# Crear entorno virtual
python -m venv venv
source venv/bin/activate  # Linux/Mac
# venv\Scripts\activate   # Windows

# Instalar dependencias
pip install -r requirements.txt

# Instalar navegador Chromium para Playwright
playwright install chromium
playwright install-deps chromium

# Iniciar el servidor
python run.py
```

El servidor estará disponible en `http://localhost:8000`

### Docker

```bash
# Construir imagen
docker build -t scraper-api .

# Ejecutar contenedor
docker run -p 8000:8000 -v scraper-datos:/datos -e CONOCIMIENTO_DB=/datos/sitios.sqlite3 scraper-api
```

---

## Consultas y límites del extractor

### Descubrir libros

Usa `GET /buscar?q=quijote&pagina=1&fuente=todas` o indica una sola fuente. Cada adaptador se registra en `app/services/providers.py`.

| Fuente | Servicio | Alcance |
|---|---|---|
| `gutenberg` | [Gutendex](https://gutendex.com/) | Libros HTML y secciones |
| `wikisource` | [Wikisource](https://es.wikisource.org/) | Obras y páginas en español |
| `ciudadseva` | [Ciudad Seva](https://ciudadseva.com/) | Enlaces a textos en español |
| `textos` | [Textos.info](https://www.textos.info/) | Sugerencias del catálogo en la primera página, solo fichas |
| `openlibrary` | [Open Library](https://openlibrary.org/dev/docs/api/search) | Fichas bibliográficas |

- `grupos` reúne coincidencias de título sin tildes, puntuación ni diferencias de mayúsculas. Los índices empiezan en cero y apuntan a `resultados`. Comprueba el autor y la edición antes de combinar libros homónimos.
- `GET /alternativas?titulo=Quijote&excluir=...` devuelve candidatos de fuentes de lectura por título. El parámetro opcional `excluir` omite una URL. La disponibilidad del contenido depende de la página de destino.
- `GET /fuentes` enumera las integraciones. `GET /fuentes/estado` informa de la última consulta externa en este proceso. Puede mostrar `sin_datos` si únicamente se ha usado la caché.
- `GET /validar?url=...` comprueba el destino y si devuelve HTML. El modo `extraccion` indica que se intentará leer la página. Solo `/leer` confirma que se pudo recuperar texto.
- `GET /novela` devuelve `finalizada` como verdadero, falso o nulo según el estado publicado. Si deja de coincidir el patrón de capítulos aprendido, el extractor vuelve a analizar la página y compara los candidatos.
- `total` cuenta resultados en la página actual. La paginación se aplica por fuente. Una misma obra puede tener varias ediciones o proveedores.
- Si falla un proveedor, se conservan los otros resultados y se informa en `fuentes_fallidas`. Si fallan todos, la respuesta es HTTP 502.
- `GET /novela?url=...` intenta leer JSON-LD, Open Graph, Dublin Core y HTML. Incluye ISBN, editorial, fecha de publicación, idioma y otros campos opcionales. Los datos ausentes pueden ser nulos.

### Interpretar el índice y detectar novedades

El índice ordena por volumen y número, reconoce romanos y decimales y mantiene las posiciones de secciones sin numeración. Gutenberg conserva el orden editorial. `duplicados` cuenta enlaces repetidos detectados, incluidos los que solo difieren en parámetros de seguimiento comunes. Se conservan enlaces diferentes que compartan número y se señalan en `numeros_repetidos`.

`posibles_faltantes` contiene intervalos de enteros entre números observados por volumen. Por ejemplo, si aparecen 2 y 5, el intervalo va de 3 a 4. Una numeración intencional, un índice parcial o el límite de páginas pueden producir huecos.

```bash
curl -G http://localhost:8000/actualizaciones \
  --data-urlencode 'url=https://ejemplo.org/novela' \
  --data-urlencode 'ultimo_capitulo=12' \
  --data-urlencode 'max_paginas=5'
```

La comparación se hace al recibir la petición y usa el índice disponible en caché. La app decide cuándo volver a consultar y guarda el último capítulo. Si la numeración se reinicia por tomo, envía también `volumen`. `hay_nuevos` vale `null` si el índice consultado carece de números comparables. `sin_numero` cuenta secciones excluidas de la comparación. Para detectar extras compara también las URL desde la app.

### Leer un capítulo en varias páginas

`GET /leer?url=...&max_paginas=5` admite de 1 a 10 páginas. Sigue enlaces de continuación del mismo origen con indicadores de paginación como `?page=2` o `/page/2`, manteniendo la ruta del capítulo. Devuelve `paginas`, `idioma` y `parcial`. Si la continuación detectada falla, se repite o excede el límite, devuelve el texto recuperado con una advertencia. Algunos sitios usan controles JavaScript que no exponen enlaces reconocibles.

### Texto e ilustraciones

`GET /leer` conserva `contenido` como texto plano y añade una lista ordenada de `bloques`. Los tipos `titulo`, `parrafo` y `cita` contienen `fragmentos` con texto y estilos como `cursiva` y `negrita`. Los bloques `imagen` incluyen `url` y `alt`. Muestra el texto como datos y trata los enlaces de terceros como externos. La API no descarga los archivos de imagen. Usa `GET /capitulo/imagenes?url=...` para obtener solo los enlaces únicos. El indicador `parcial` también avisa ante algunas marcas de continuación al final del texto.

### Solicitudes por lotes

```bash
curl -X POST http://localhost:8000/api/v1/capitulos/lote \
  -H 'Content-Type: application/json' \
  -d '{"urls":["https://es.wikisource.org/wiki/El_almohad%C3%B3n_de_pluma"],"max_paginas":2}'
```

Envía de 1 a 10 URL. Cada elemento admite hasta 5 páginas, con 2 por defecto. Los lotes conservan el orden, omiten URL idénticas y limitan el texto plano devuelto a 2 MB en total. Cada elemento informa de su propio error o acceso. Usa `/leer` para los bloques y las imágenes.

Para ejecutar el mismo lote en segundo plano, envía el JSON a `POST /trabajos` y consulta `GET /trabajos/{id}` con el identificador recibido. Los estados son `pendiente`, `procesando`, `completado` y `error`. El identificador da acceso al resultado, así que mantenlo privado. La cola usa dos trabajadores y admite 16 trabajos, incluidos los completados que se conservan cinco minutos. Es local al proceso y se pierde al reiniciar. Usa un solo proceso o afinidad de solicitudes si dependes de esta cola.

### Acceso y operación

- Las rutas del extractor admiten el prefijo `/api/v1` y mantienen las rutas originales. `GET /health` permite comprobar el proceso sin consultar fuentes externas. Las respuestas de al menos 1024 bytes admiten gzip.
- Configura `API_KEY` para exigir `X-API-Key` en las rutas del extractor. Si se omite, siguen abiertas. La comprobación de salud es pública. Mantén las claves en el servidor y usa HTTPS. Los diagnósticos también requieren `X-Admin-Key`.
- Para una app privada distribuida como APK puedes activar `PUBLIC_APP=true`. Esto desactiva la API_KEY para la aplicación y conserva el límite por IP de `SOLICITUDES_MINUTO`. No incrustes claves dentro del APK.
- `SOLICITUDES_MINUTO` limita las solicitudes por dirección IP y proceso (120 por defecto). Tras un proxy configura los remitentes de confianza. Se espera hasta un segundo para obtener uno de los cuatro cupos de extracción. Al saturarse, se devuelve 429 con `Retry-After`.
- Cada proceso admite dos descargas concurrentes por host. Reintenta una vez ante errores temporales de transporte y HTTP 502, 503 o 504 sin `Retry-After`. Las respuestas 429 se respetan.
- Para una prueba reproducible en la máquina local, ejecuta `PYTHONPATH=. python -B tests/load_local.py`. Usa Uvicorn en 127.0.0.1 con descargas simuladas y mide 96 peticiones con 12 clientes. La velocidad de los proveedores reales afecta al rendimiento en producción.

## Endpoints

### `GET /`
Estado general de la API.

```json
{
  "estado": "activo",
  "version": "6.0.0-clean",
  "sitios_aprendidos": 3
}
```

---

### `GET /capitulos/inteligente`

Lista los capítulos de un libro dado su URL.

**Parámetros:**

| Parámetro | Tipo | Default | Descripción |
|-----------|------|---------|-------------|
| `url` | `string` | requerido | URL del libro o índice de capítulos |
| `max_paginas` | `int` | `100` | Entre 1 y 100 páginas por recorrido |
| `extraer_texto` | `bool` | `false` | Si `true`, extrae el texto de los primeros capítulos |
| `max_textos` | `int` | `3` | Entre 1 y 10 intentos cuando `extraer_texto=true` |

**Ejemplo:**

```bash
# Listar capítulos de una novela en buenovela.com
curl "http://localhost:8000/capitulos/inteligente?url=https://www.buenovela.com/libro/La-Virgen-del-Mafioso_31000746512"

# Con extracción de texto
curl "http://localhost:8000/capitulos/inteligente?url=<url>&extraer_texto=true&max_textos=1"
```

**Respuesta:**

```json
{
  "total": 245,
  "capitulos": [
    {
      "titulo": "Capítulo 1 Entre Paredes",
      "url": "https://www.buenovela.com/libro/.../Capítulo-1-Entre-Paredes_8161529"
    },
    {
      "titulo": "Capítulo 5 (VIP)",
      "url": "https://www.webnovel.com/book/.../123456",
      "es_paga": true,
      "mensaje": "Capítulo premium/VIP de webnovel."
    }
  ],
  "aprendido_de": "buenovela.com",
  "confianza": 0.85
}
```

---

### `GET /leer`

Extrae el texto completo de un capítulo.

```bash
curl "http://localhost:8000/leer?url=https://www.buenovela.com/libro/.../Capítulo-1_8161529"
```

**Respuesta:**

```json
{
  "url": "https://...",
  "acceso": "libre",
  "contenido": "Isabella Bianchi vio cómo su vida se trazaba..."
}
```

---

### `GET /conocimiento`

Muestra lo que el sistema ha aprendido de cada sitio.

```bash
curl "http://localhost:8000/conocimiento"
```

---

### `GET /debug`

Información de diagnóstico para una URL. Útil para detectar bloqueos.

```bash
curl "http://localhost:8000/debug?url=https://sitio-problematico.com/novela"
```

---

##  Arquitectura

```
scraper-api/
├── app/
│   ├── api/
│   │   └── endpoints.py        # Rutas FastAPI
│   ├── core/
│   │   └── knowledge.py        # Base de conocimiento persistente
│   ├── services/
│   │   ├── scraper_service.py  # Lógica principal de scraping
│   │   └── detector_service.py # Análisis y aprendizaje de estructura
│   ├── utils/
│   │   ├── browser.py          # HTTP validado y Playwright
│   │   └── text_parser.py      # Heurísticas de extracción de texto
│   └── main.py                 # App FastAPI
├── run.py                      # Punto de entrada
├── requirements.txt
├── Dockerfile
└── conocimiento_scraper.json   # Datos anteriores para importación opcional
```

### Flujo de extracción

```
URL → Normalización → ¿Sitio especial? ─── sí ──► Handler dedicado (webnovel, etc.)
                                         │
                                         no
                                         ▼
                                ¿Conocimiento previo?
                                 ├── sí → _extraer_con_conocimiento()
                                 └── no → _extraer_y_aprender() → HTML → Detector
                                                 ▼
                                    ¿ID de libro en URL?
                                     ├── sí → book_catalog API paginada
                                     └── no → paginación por botón/URL
```

---

##  Cómo funciona el aprendizaje

1. **Primera visita** a un sitio nuevo: se intenta descargar el HTML y se usa Playwright cuando hace falta.
2. El `DetectorInteligente` analiza:
   - Selectores CSS con mayor densidad de texto
   - Patrones de URL de los capítulos detectados
   - Tipo de paginación (botón "siguiente", URL `/page/N`, etc.)
3. El conocimiento se guarda en SQLite con un score de confianza.
4. **Visitas siguientes**: se usa el conocimiento guardado — más rápido, sin Playwright si no es necesario.

---

## Responsabilidades del extractor y la aplicación

El extractor recibe una consulta o URL pública y devuelve datos JSON. Solo mantiene información técnica de los sitios, caché y métricas. No requiere una cuenta de lector.

| API de extracción | Futura aplicación |
|---|---|
| `GET /buscar?q=quijote&pagina=1` consulta cinco catálogos | Mostrar resultados y buscar dentro de la biblioteca personal |
| `GET /novela?url=...` extrae la ficha disponible | Guardar libros, favoritos y listas |
| `GET /capitulos/inteligente?url=...` devuelve el índice observado | Comparar índices, detectar novedades y notificar |
| `GET /leer?url=...` devuelve texto accesible | Mostrar texto, guardar copias locales, marcadores y progreso |

Las cuentas y la sincronización entre dispositivos, si se necesitan, pertenecen a un servicio separado de la aplicación. Los diagnósticos del extractor usan una clave administrativa independiente.

Para leer secciones de Gutenberg pasa la URL completa del capítulo con `URLSearchParams`, incluido el fragmento `#`.

## Integración con una app de lectura

Consulta los esquemas de respuesta en [Swagger](http://localhost:8000/docs) o usa `/openapi.json` para generar un cliente. El usuario proporciona la URL pública del libro. La aplicación puede pedir el índice primero y cargar el capítulo seleccionado al tocarlo.

```js
async function consultar(base, ruta, parametros) {
  const destino = new URL(ruta, base)
  destino.search = new URLSearchParams(parametros)
  const respuesta = await fetch(destino)
  if (!respuesta.ok) throw new Error("HTTP " + respuesta.status)
  return respuesta.json()
}

async function listar(base, url) {
  const indice = await consultar(base, "/capitulos/inteligente", { url, max_paginas: 3 })
  if (indice.error) throw new Error(indice.error)
  return indice.capitulos
}

async function leer(base, capitulo) {
  if (capitulo.es_paga) return { mensaje: "Requiere acceso en el sitio original" }
  const datos = await consultar(base, "/leer", { url: capitulo.url })
  if (datos.acceso === "libre") return { texto: datos.contenido }
  return { mensaje: datos.mensaje }
}
```

- Muestra el contenido como texto plano y conserva los saltos de línea. Guarda los favoritos y la posición de lectura en la app.
- Un índice vacío sin `error` indica que el detector no identificó capítulos. El total cuenta los enlaces encontrados durante el recorrido. Puede ser parcial.
- Con `extraer_texto=true` cada elemento puede incluir `contenido` o `contenido_error`. La marca `es_paga` es orientativa. Su ausencia no garantiza acceso.
- HTTP 422 indica parámetros inválidos o un destino no admitido. Ante 429 espera el intervalo de `Retry-After`. Un 502 indica un fallo al procesar la fuente. Con HTTP 200 comprueba también `error` o `acceso`.
- `GET /metricas` muestra solicitudes, éxitos y duración media por ruta y dominio para los últimos 500 pares usados en cada proceso. Los contadores se reinician al reiniciar el proceso.

## Operación

Cada proceso agrupa peticiones idénticas simultáneas en una sola extracción. Admite cuatro trabajos distintos simultáneos y reutiliza un Chromium con un contexto nuevo por página. La caché conserva hasta 32 documentos de hasta 500 000 caracteres durante 60 segundos. Las búsquedas se guardan por fuente, consulta y página durante 180 segundos en SQLite (hasta 256 entradas, con un máximo de 250 KB por entrada). El lector de Gutenberg reutiliza hasta tres índices en ventanas de cinco minutos. Se permiten peticiones HTTP y HTTPS a destinos públicos en sus puertos estándar. Cada descarga admite hasta 5 MB descomprimidos. Los sitios que requieren sesión, recursos no admitidos o interacción pueden devolver resultados incompletos.

Las rutas de diagnóstico, métricas y conocimiento requieren la cabecera `X-Admin-Key` y quedan cerradas si no se configura `ADMIN_KEY`. Mantén esa clave fuera de la app. Configura `CORS_ORIGINS` con los orígenes web separados por comas (por defecto localhost en los puertos 5173 y 3000). Antes de exponerla a internet, usa HTTPS y limita las solicitudes por IP, especialmente en las rutas públicas de extracción. Evita enviar URLs con secretos.

SQLite usa por defecto `/tmp/conocimiento_scraper.sqlite3`. Configura `CONOCIMIENTO_DB` en un volumen persistente para conservar los datos al reemplazar el contenedor. Si la tabla está vacía se importa el JSON indicado por `CONOCIMIENTO_PATH` (por defecto `/tmp/conocimiento_scraper.json`). El original queda intacto. Para importar el archivo del repositorio en local, inicia con `CONOCIMIENTO_PATH=./conocimiento_scraper.json python run.py`.

## Pruebas

```bash
python -B -m unittest discover -s tests
# Con Chromium instalado
PRUEBA_CHROMIUM=1 python -B -m unittest discover -s tests
# Incluye consultas reales. Las fuentes externas pueden cambiar o estar caídas.
PRUEBA_RED=1 PRUEBA_CHROMIUM=1 python -B -m unittest discover -s tests
```

## 👤 Autor

Hecho por [@artichua](https://github.com/artichua)

---

## 📄 Licencia

Uso personal / educativo. Respetar los términos de servicio de cada sitio web.
