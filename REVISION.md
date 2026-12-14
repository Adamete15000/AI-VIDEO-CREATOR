# Revisión del repositorio `AI-VIDEO-CREATOR`

**Fecha:** 14 de diciembre de 2026
**Repo:** `Adamete15000/AI-VIDEO-CREATOR` (privado) · 10 commits · último push 2025-11-10
**Stack:** FastAPI + MongoDB + MoviePy · React 19 (CRA/craco) + Tailwind + shadcn/ui

Es un proyecto generado con Emergent: un generador de vídeos cortos que, a partir de un tema,
escribe un guion con un LLM, genera 5 imágenes y las monta en un `.mp4` con MoviePy.

El código está bien organizado para lo que es, y el flujo funciona. Pero tenía **tres problemas que
impedían usarlo fuera de la plataforma de Emergent** y un **secreto expuesto en el historial**. Eso es
lo que he arreglado. Todo verificado: los tests pasan y el frontend compila.

---

## 🔴 Crítico

### 1. Una clave de API está en el historial de Git

El commit `858a5fd` incluyó `backend/.env` con `EMERGENT_LLM_KEY=sk-emergent-…`. Ya no está en
`HEAD`, pero es recuperable con `git log -p --all -- backend/.env` por cualquiera con acceso al repo,
para siempre.

**Rótala.** Es lo único que te protege de verdad. Los pasos y el comando para purgar el historial
están en [`SECURITY.md`](./SECURITY.md). No he tocado la clave ni el historial de Git: solo se puede
hacer desde tu cuenta y reescribiendo commits, y eso es decisión tuya.

### 2. El proyecto no se podía instalar (`emergentintegrations` no existe en PyPI)

`requirements.txt` incluía `emergentintegrations==0.1.0`, el paquete privado de Emergent, que no está
publicado. `pip install -r requirements.txt` fallaba y el `server.py` no arrancaba en ninguna máquina
que no fuese su plataforma.

**Solución:** nuevo `backend/providers.py` que sustituye ese paquete por clientes estándar — `openai`
para el guion y `google-genai` para las imágenes, ambos ya presentes en `requirements.txt`. Además es
una mejora: ahora vale **cualquier proveedor compatible con la API de OpenAI** (Groq, OpenRouter,
Together, Ollama…) cambiando `LLM_BASE_URL` y `LLM_MODEL`, en vez de depender de un intermediario.
Verificado con `pip install --dry-run`: resuelve las 116 dependencias.

### 3. El frontend no compilaba (`npm install` fallaba)

Sin `package-lock.json`, npm resolvía `date-fns@4` y chocaba con `react-day-picker@8`, que exige
`date-fns@^2 || ^3`. Al arreglar eso aparecía el siguiente: `react-day-picker@8` no soporta React 19.

**Solución:** `react-day-picker@^9` + `date-fns@^4` y `calendar.jsx` reescrito con la API de la v9.
Instalación y `npm run build` verificados (156 KB gzip de JS). De paso queda el `package-lock.json`
commiteado, así que las instalaciones futuras son reproducibles.

---

## 🔁 Segunda pasada: probar el pipeline de verdad

En la primera revisión no pude ejecutar la generación de vídeo (faltaban las claves y el paquete
privado). Al desacoplarlo ya se puede, así que monté una prueba que **genera un mp4 real** con el LLM,
las imágenes y Mongo simulados. Aparecieron dos bugs que ningún análisis estático habría visto:

### El rótulo de escena nunca se dibujaba

`TextClip(f"Scene {i+1}", fontsize=50, font="Arial", ...)` usaba la firma de MoviePy 1.x. En 2.x la
firma es `TextClip(font=<ruta>, text=..., font_size=...)`, y la llamada lanzaba
`multiple values for argument 'font'`. Estaba dentro de un `try/except` que solo escribía un warning,
así que **llevaba desde noviembre generando vídeos sin rótulo sin que nadie se enterase**.

### El render se quedaba sin memoria

Cada escena montaba un `CompositeVideoClip` para superponer el texto. Eso duplica los buffers: unos
**100 MB por escena** a 1080x1920. Con 5 escenas son ~700 MB y el proceso moría por OOM (`Killed`)
en una máquina de 1 GB — es decir, el flujo normal de la app no cabía en un contenedor pequeño.

**Solución:** el rótulo se dibuja con Pillow sobre el propio bitmap (`_draw_scene_label`) antes de
crear el `ImageClip`. Mismo resultado visual, sin clips extra. También probé `concatenate_videoclips`
con `method="chain"` (teóricamente más rápido), pero consume aún más memoria al escribir, así que se
queda `compose` con un comentario explicando por qué.

**Resultado verificado** (`backend/tests/test_pipeline.py`, ahora en el repo):

```
guion -> 5 imágenes -> job-e2e.mp4
status: completed · 40 KB · 15,0 s · 1080x1920 · 24 fps
```

El test comprueba status, existencia del fichero, formato, duración y fps. Corre con `RUN_SLOW=1`
y está también en el CI, así que la próxima subida de MoviePy que rompa esto se verá en el PR.

### Otras mejoras de esta pasada

- **Imágenes compuestas para el encuadre.** El prompt ahora incluye la pista de composición
  (`vertical 9:16`, `wide 16:9`, `square 1:1`). Antes se pedían imágenes cuadradas y el vídeo vertical
  salía con bandas negras.
- **`/api/health` acotado a 2 s.** El ping a Mongo heredaba los 5 s del cliente, justo el límite del
  `HEALTHCHECK` del Dockerfile: el contenedor se marcaba unhealthy por timeout en vez de por estado.
- **`requirements.txt` de 116 a 42 paquetes.** Calculé el árbol real de dependencias con `pipdeptree`
  desde lo que el código importa, y quité lo que nadie necesita (`stripe`, `boto3`, `bcrypt`, `passlib`,
  `python-jose`, `pandas`, `litellm`, `huggingface_hub`, `s5cmd`, `jq`, `pandas`…).
  **Verificado en un venv limpio**: instala, y los 8 tests pasan.
- **Los tests ya no se pisan.** El smoke test stubbeaba `moviepy` en `sys.modules` y rompía el test
  del pipeline. Ahora solo stubbea si la librería real no está instalada, y marca el stub.

---

## 🟠 Importante

| Problema | Arreglo |
| --- | --- |
| **CORS abierto**: `allow_origins="*"` con `allow_credentials=True` es una combinación que los navegadores rechazan y que dejaba la API accesible desde cualquier web | Sin CORS por defecto; solo se activa con `CORS_ORIGINS` explícito |
| **Fuga de internals**: `detail=f"... {str(e)}"` devolvía al cliente rutas del servidor y mensajes del SDK (que a veces incluyen la clave) | Mensajes genéricos al cliente; traza completa solo en los logs (`logger.exception`) |
| **Jobs que se quedan colgados**: si el proceso se reinicia a mitad, el vídeo queda en `generating` para siempre | Al arrancar se marcan como `failed` los jobs parados más de `STUCK_JOB_TIMEOUT_MINUTES` |
| **`TextClip(font='Arial')`** falla en Linux (no existe) y el rótulo desaparecía en silencio | Detección de fuentes reales (DejaVu/Liberation) + aviso en el log si no hay ninguna |
| **Sin validación** del `aspect_ratio` (aceptaba `4:3` y caía a 16:9 sin decir nada) ni de `platform` | `Literal` en Pydantic → 422 con mensaje claro |
| **Barra de progreso falsa**: `Progress value={50}` pintaba un 50 % inventado | Barra indeterminada + segundos transcurridos desde `created_at` |
| **`undefined/api/videos`**: sin `REACT_APP_BACKEND_URL` la URL se construía con el string "undefined" | Fallback a ruta relativa `/api` (funciona detrás de un proxy) |
| Errores del backend no se mostraban: el frontend siempre decía "Failed to create video" | Se muestra el `detail` real de FastAPI |
| Sin `.env.example`, sin `.gitignore` para el backend (así se coló el `.env`), `.gitignore` con una línea rota (`android-sdk/ -e`), `.gitconfig` de Emergent commiteado, un `.mp4` de 43 KB versionado | Todo corregido; `.env`, `*.mp4` y artefactos excluidos |

---

## 🟡 Añadido

- **`README.md`** de verdad. El original era literalmente `# Here are your Instructions`.
- **`SECURITY.md`** con la rotación de la clave y cómo purgar el historial.
- **`backend/.env.example`** y **`frontend/.env.example`** con todas las variables documentadas.
- **Tests** (`backend/tests/test_smoke.py`, 5 pasan): arranca la app con las dependencias pesadas
  stubbeadas y comprueba rutas, validación, healthcheck y que CORS no queda abierto por accidente.
- **`GET /api/health`**: estado del servicio, MongoDB y proveedores de IA configurados.
- **`Dockerfile` + `docker-compose.yml`** (Mongo + backend con ffmpeg y fuentes + frontend con nginx
  que proxya `/api`). `docker compose up --build` y a correr.
- **CI** (`.github/workflows/ci.yml`): lint + tests en el backend, build del frontend en cada push.
- **`ruff`** configurado (`backend/pyproject.toml`) con criterio pragmático para código heredado.
- `requirements.txt` (runtime, 116) separado de `requirements-dev.txt` (lint y tests).

---

## ⚪ Lo que he dejado como estaba (y por qué)

- **`server.py` sigue en un solo fichero de ~600 líneas.** Se podría partir en
  `models/`, `services/`, `routes/`, pero es un cambio grande que no arregla ningún bug y hace el diff
  ilegible. Si el proyecto crece, es el momento.
- **De 140 dependencias a 116**, pero siguen ahí paquetes que este proyecto no usa (`stripe`, `boto3`,
  `bcrypt`, `passlib`, `python-jose`, `pandas`, `huggingface_hub`…). Son residuos del scaffold. No los
  he quitado sin poder ejecutar la app contra APIs reales: prefiero que decidas tú con margen de error
  cero. Empezaría por `stripe`, `bcrypt` y `passlib`, que no aparecen en ningún import.
- **`BackgroundTasks` como cola de trabajos.** No sobrevive a reinicios ni se reparte entre réplicas.
  Para producción real toca RQ/Celery/Arq. Para uso personal, va sobrado.
- **Sin autenticación ni rate limit.** Documentado en las limitaciones del README; es una decisión de
  producto, no un bug.
- **`.emergent/` y los plugins de `frontend/plugins/`** (health-check, visual-edits): son andamios de
  Emergent. Inofensivos, pero si no los usas puedes borrarlos.
- **No he tocado tu repo remoto.** Los cambios están en un commit local, listo para que lo revises y
  hagas push cuando quieras.

---

## Cómo revisar los cambios

```bash
cd AI-VIDEO-CREATOR
git log --oneline -1        # el commit con todo
git show --stat HEAD        # qué ficheros cambian
git show HEAD -- backend/server.py   # el cambio de fondo, paso a paso
```

Para subirlo a tu repo:

```bash
git push origin main
```

Si prefieres revisarlo antes en una rama:

```bash
git branch revision-2026-12 && git push origin revision-2026-12
```

## Verificación

```
ruff check .              → All checks passed
pytest                    → 6 passed, 2 skipped (rápidos)
RUN_SLOW=1 pytest         → 8 passed (incluye render real de mp4)
npm install && npm run build → Compiled successfully (156 KB gzip)
pip install -r requirements.txt (venv limpio) → 42 paquetes, OK
```

---

## Sobre el otro repo

También he echado un ojo a `liggo-ai-copy` (TypeScript, público). Está **sano**: `npm install`,
`tsc -b` y `vite build` pasan sin errores, la separación `shared/` ↔ `server/` ↔ `src/` es limpia y la
lógica de la API vive en un único `handler` reutilizado por Vite, Vercel y Netlify. Nada urgente.
Solo dos detalles cosméticos: el README dice que hay "un `.env` de plantilla en el repo" y en realidad
solo está `.env.example`, y `api/generate.ts` / `netlify/functions/generate.ts` repiten el parseo del
body (podría unificarse en un helper). Si quieres, lo toco en otra pasada.
