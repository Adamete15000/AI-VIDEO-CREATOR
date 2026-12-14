# 🎬 VideoAI — generador automático de vídeos cortos

Pegas un tema, eliges plataforma, y la app escribe el guion, genera las imágenes y monta el vídeo
(`.mp4`) listo para descargar.

- **Backend** — FastAPI + MongoDB. Guion con un LLM, imágenes con Imagen, montaje con MoviePy.
- **Frontend** — React 19 + Tailwind + componentes shadcn/ui. Dashboard, creador, ideas y librería.

> Proyecto original generado con [Emergent](https://emergent.sh) en noviembre de 2025.
> Esta versión está **desacoplada de la plataforma**: ya no depende de `emergentintegrations`, así que
> se instala y se ejecuta en cualquier máquina.

---

## Guía visual

Hay una guía interactiva de una sola página en [`docs/index.html`](docs/index.html): replica la
interfaz para clicar por ella, muestra el flujo de generación y los pasos de arranque. Se publica con
GitHub Pages tomando la rama `main` y la carpeta `/docs` (Settings → Pages). El fichero
`docs/.nojekyll` evita que Jekyll procese el contenido y rompa las rutas de la app compilada.

La web publicada (`/docs`) tiene dos partes:

| Ruta | Qué es |
| --- | --- |
| `docs/index.html` | Guía visual: réplica clicable, flujo, arranque y API |
| `docs/app/` | **La aplicación real**, compilada en modo demo (`npm run build:demo`) |

En modo demo el backend se simula en el navegador (`src/lib/demoApi.js`), así que la app funciona
como web estática: se puede crear un vídeo, verlo en la tarjeta y descargarlo. Lógicamente no genera
contenido nuevo con IA — eso necesita el backend y las claves.

Para verla en local, abre `docs/index.html` directamente en el navegador (no necesita servidor). Para
la app compilada hace falta servir la carpeta (`python3 -m http.server -d docs`), porque carga
ficheros por HTTP.

Regenerar la app publicada tras tocar el frontend:

```bash
cd frontend && npm run build:demo && rm -rf ../docs/app && cp -r build ../docs/app
```

## Arranque rápido (Docker, lo más fácil)

```bash
cp backend/.env.example backend/.env
# edita backend/.env y pon al menos LLM_API_KEY y (opcional) GOOGLE_API_KEY
docker compose up --build
```

- Frontend: <http://localhost:3000>
- API + Swagger: <http://localhost:8000/docs>
- Healthcheck: <http://localhost:8000/api/health>

## Arranque manual

Requisitos: **Python 3.11+**, **Node 20+**, **ffmpeg** (lo usa MoviePy para codificar el vídeo) y
**MongoDB** (local o Atlas).

```bash
# 1) Base de datos (si no tienes una a mano)
docker run -d -p 27017:27017 --name mongo mongo:7

# 2) Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # -r requirements-dev.txt si vas a tocar código
cp ../backend/.env.example .env          # y rellena las claves
uvicorn server:app --reload --port 8000

# 3) Frontend (otra terminal)
cd frontend
npm install
cp .env.example .env                     # REACT_APP_BACKEND_URL=http://localhost:8000
npm start
```

## Configuración

Todas las variables viven en `backend/.env` (plantilla en `backend/.env.example`).

| Variable | Obligatoria | Por defecto | Para qué |
| --- | --- | --- | --- |
| `MONGO_URL` | sí | — | Cadena de conexión de MongoDB |
| `DB_NAME` | no | `video_automation_db` | Base de datos a usar |
| `LLM_API_KEY` | sí¹ | — | Clave del proveedor de texto |
| `LLM_BASE_URL` | no | `https://api.openai.com/v1` | Groq, OpenRouter, Together, Ollama… |
| `LLM_MODEL` | no | `gpt-4o-mini` | Modelo de texto |
| `GOOGLE_API_KEY` | no | — | Imagen (Google AI Studio). Sin ella: fondos de relleno |
| `IMAGE_MODEL` | no | `imagen-3.0-generate-002` | Modelo de imagen |
| `CORS_ORIGINS` | no | *(vacío)* | Orígenes permitidos, separados por comas |
| `VIDEOS_DIR` | no | `backend/videos` | Dónde se guardan los mp4 |
| `STUCK_JOB_TIMEOUT_MINUTES` | no | `30` | Minutos tras los que un job colgado se marca fallido |

¹ Sin clave de texto la API arranca, pero los endpoints de generación devuelven error explicando qué falta.

> Cualquier proveedor **compatible con la API de OpenAI** sirve: cambia `LLM_BASE_URL` y `LLM_MODEL`.
> Es la forma más barata de correr esto (Groq y OpenRouter tienen niveles gratuitos).

## API

| Método | Ruta | Descripción |
| --- | --- | --- |
| `GET` | `/api/health` | Estado del servicio, MongoDB y proveedores |
| `GET` | `/api/` | Info de la API |
| `POST` | `/api/ideas/generate` | 8 ideas de contenido a partir de un tema |
| `POST` | `/api/videos/create` | Encola la creación de un vídeo (`platform`, `aspect_ratio`) |
| `GET` | `/api/videos` | Lista los últimos 100 vídeos |
| `GET` | `/api/videos/{id}` | Detalle de un vídeo |
| `GET` | `/api/videos/{id}/download` | Descarga el mp4 |

Ejemplo:

```bash
curl -X POST http://localhost:8000/api/videos/create \
  -H 'Content-Type: application/json' \
  -d '{"topic": "3 trucos de productividad", "platform": "tiktok", "aspect_ratio": "9:16"}'
```

`platform` ∈ `instagram | tiktok | youtube` · `aspect_ratio` ∈ `auto | 9:16 | 16:9 | 1:1`

## Cómo funciona

```
POST /api/videos/create
        │  guarda el job en Mongo (status=queued) y responde al instante
        ▼
BackgroundTask
        │  1. generar guion  ──────────────► proveedor de texto
        │  2. generar imágenes (5 escenas) ─► Imagen (o fondos de relleno)
        │  3. montar mp4 con MoviePy ───────► VIDEOS_DIR/{id}.mp4
        ▼
   status=completed  (el frontend sondea /api/videos cada 5 s)
```

Si el vídeo no se genera, el `status` pasa a `failed` con el motivo. Al arrancar, la API marca como
fallidos los jobs que se quedaron en `queued`/`generating` más de `STUCK_JOB_TIMEOUT_MINUTES`.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest tests -q            # 6 tests rápidos (~5 s)

RUN_SLOW=1 pytest tests -q # incluye el pipeline completo (~55 s)
```

- `tests/test_smoke.py` — arranca la app, comprueba rutas, validación de entrada, healthcheck y que
  CORS no queda abierto por accidente.
- `tests/test_pipeline.py` — genera un **mp4 real** con MoviePy (LLM, imágenes y Mongo simulados) y
  verifica formato, duración y fps. Es el test que detecta roturas al subir de versión de MoviePy.

```bash
cd backend && ruff check .   # lint (configuración en backend/pyproject.toml)
```

## Estructura

```
backend/
  server.py          API FastAPI, modelos, rutas y tarea de generación
  providers.py       Capa de proveedores de IA (texto e imágenes)
  requirements.txt   dependencias de runtime
  requirements-dev.txt
  tests/test_smoke.py
  .env.example
frontend/
  src/App.js         Rutas y vistas (dashboard, crear, ideas, librería)
  src/components/ui/ Componentes shadcn/ui
  .env.example
```

## Limitaciones conocidas

- **Sin autenticación ni rate limit.** Cualquiera con acceso a la API puede gastar tu cuota de IA.
  No la expongas a internet sin poner algo delante (API key, reverse proxy con auth…).
- Un job por proceso: `BackgroundTasks` no sobrevive a un reinicio ni se reparte entre réplicas.
  Para producción, cámbialo por una cola real (RQ, Celery, Arq).
- El mp4 no lleva audio ni subtítulos; el rótulo es solo el número de escena.
- Los vídeos se acumulan en disco: no hay limpieza automática.
- El render pide ~700 MB de RAM con 5 escenas a 1080x1920 (MoviePy compone en memoria).

## Licencia

Sin licencia declarada. Si quieres publicarlo, añade un `LICENSE` (MIT es lo habitual).
