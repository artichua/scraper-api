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
docker run -p 8000:8000 -v scraper-datos:/datos -e CONOCIMIENTO_DB=/datos/sitios.sqlite3 -e LECTURA_DB=/datos/lectura.sqlite3 scraper-api
```

---

##  Endpoints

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
| `max_paginas` | `int` | `10` | Entre 1 y 20 páginas por recorrido |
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
│   │   ├── browser.py          # requests + Playwright con stealth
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
                                 └── no → _extraer_y_aprender() → Playwright → Detector
                                                 ▼
                                    ¿ID de libro en URL?
                                     ├── sí → book_catalog API paginada
                                     └── no → paginación por botón/URL
```

---

##  Cómo funciona el aprendizaje

1. **Primera visita** a un sitio nuevo: Playwright renderiza la página completa.
2. El `DetectorInteligente` analiza:
   - Selectores CSS con mayor densidad de texto
   - Patrones de URL de los capítulos detectados
   - Tipo de paginación (botón "siguiente", URL `/page/N`, etc.)
3. El conocimiento se guarda en SQLite con un score de confianza.
4. **Visitas siguientes**: se usa el conocimiento guardado — más rápido, sin Playwright si no es necesario.

---

## Cuentas y biblioteca de lectura

Para crear una cuenta usa `POST /auth/registro` con JSON `{"usuario":"lector","clave":"una clave de ejemplo"}`. Usa el mismo formato en `POST /auth/login`. El nombre admite entre 3 y 50 letras ASCII, números, puntos, guiones y guiones bajos. La clave requiere de 12 a 256 caracteres. Guarda `access_token` en el almacén seguro del dispositivo. Las sesiones duran 30 días y `POST /auth/logout` revoca la sesión actual.

Envía `Authorization: Bearer <access_token>` en las rutas personales. Los identificadores de la tabla se sustituyen por el número recibido al agregar el libro.

| Petición | Resultado |
|---|---|
| `GET /novela?url=...` | Ficha pública con título, autor, portada, sinopsis, géneros, idioma, estado y total cuando la fuente lo indica. Los campos desconocidos pueden ser nulos. |
| `GET /buscar?q=quijote&pagina=1` | Busca por nombre o autor en Gutendex y devuelve enlaces HTML de Gutenberg. Usa `fuente=biblioteca` para buscar solo entre tus libros. |
| `POST /biblioteca` | Enviar `{"url":"https://www.gutenberg.org/ebooks/2000.html.images"}`. Devuelve la ficha con su `id`. |
| `GET /biblioteca?favoritos=true` | Filtra por favoritos. Omite el parámetro para ver todos. Admite `q`. |
| `GET /biblioteca/{id}` | Recupera la ficha y el progreso de lectura. |
| `PATCH /biblioteca/{id}` | Acepta `{"favorito":true,"capitulo":"https://ejemplo.org/1","posicion":320}`. Los campos son opcionales. Usa un desplazamiento en caracteres desde el inicio del texto. Cambiar de capítulo reinicia la posición si se omite. |
| `POST /biblioteca/{id}/actualizar` | La primera consulta registra el índice. Las siguientes devuelven enlaces descubiertos desde entonces en `nuevos`. Conserva el mismo `max_paginas` para comparar recorridos equivalentes. |
| `GET /descargar?url=...` | Devuelve un archivo JSON con el texto de un capítulo accesible. La app debe guardar el archivo en el dispositivo y abrirlo localmente sin red. |
| `DELETE /biblioteca/{id}` | Elimina el libro, su progreso y el registro de capítulos detectados de la cuenta. |

La comprobación de novedades se ejecuta bajo demanda. Para leer capítulos de Gutenberg pasa la URL completa del elemento de `capitulos` mediante `URLSearchParams`, incluido el fragmento `#`. Los libros sin índice reconocido pueden aparecer como un único texto. El catálogo externo depende de la disponibilidad de [Gutendex](https://gutendex.com/).

Las cuentas y bibliotecas usan `LECTURA_DB` (por defecto `/tmp/lectura.sqlite3`). El workflow monta el volumen Docker `scraper-datos` en `/datos` para ambas bases. Haz una copia de los datos previos a la primera sustitución del contenedor, porque el volumen no importa su sistema de archivos anterior.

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

Cada proceso admite cuatro extracciones simultáneas y reutiliza un Chromium con un contexto nuevo por página. La caché conserva hasta 32 documentos de hasta 500 000 caracteres durante 60 segundos. Se permiten peticiones HTTP y HTTPS a destinos públicos en sus puertos estándar. Cada descarga admite hasta 5 MB descomprimidos. Los sitios que requieren sesión, recursos no admitidos o interacción pueden devolver resultados incompletos.

Las rutas de diagnóstico, métricas y conocimiento requieren la cabecera `X-Admin-Key` y quedan cerradas si no se configura `ADMIN_KEY`. Mantén esa clave fuera de la app. Configura `CORS_ORIGINS` con los orígenes web separados por comas (por defecto localhost en los puertos 5173 y 3000). Antes de exponerla a internet, usa HTTPS y limita las solicitudes por IP, especialmente en registro, login y las rutas públicas de extracción. Evita enviar URLs con secretos.

SQLite usa por defecto `/tmp/conocimiento_scraper.sqlite3`. Configura `CONOCIMIENTO_DB` en un volumen persistente para conservar los datos al reemplazar el contenedor. Si la tabla está vacía se importa el JSON indicado por `CONOCIMIENTO_PATH` (por defecto `/tmp/conocimiento_scraper.json`). El original queda intacto. Para importar el archivo del repositorio en local, inicia con `CONOCIMIENTO_PATH=./conocimiento_scraper.json python run.py`.

## Pruebas

```bash
python -B -m unittest discover -s tests
# Con Chromium instalado
PRUEBA_CHROMIUM=1 python -B -m unittest discover -s tests
```

## 👤 Autor

Hecho por [@artichua](https://github.com/artichua)

---

## 📄 Licencia

Uso personal / educativo. Respetar los términos de servicio de cada sitio web.
