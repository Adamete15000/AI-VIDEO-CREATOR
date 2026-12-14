# 🔐 Seguridad — acción pendiente

## 1. Hay una clave de API en el historial de Git (¡rótala!)

El commit `858a5fd` (*auto-commit for 4883dd54…*) incluyó un fichero `backend/.env` con una
credencial real:

```
EMERGENT_LLM_KEY=sk-emergent-…   ← expuesta en el historial
```

El fichero ya no está en `HEAD`, pero **sigue siendo recuperable** con
`git log -p --all -- backend/.env` por cualquiera que tenga acceso al repositorio (y para siempre
si algún día lo haces público o un fork lo copia).

### Qué hacer, en este orden

1. **Rotar la clave** en el panel del proveedor (Emergent / OpenAI / el que corresponda). Rotar
   invalida el valor antiguo: es lo único que te protege de verdad. Borrar el commit no sirve.
2. Revisar el consumo de la cuenta por si hubo uso no autorizado.
3. **Purgar el historial** (opcional, pero recomendable antes de publicar el repo). Con
   [git-filter-repo](https://github.com/newren/git-filter-repo):

   ```bash
   pip install git-filter-repo
   git filter-repo --path backend/.env --path frontend/.env --invert-paths
   git push --force --all
   ```

   Aviso: reescribe todos los hashes. Si alguien más tiene el repo clonado, tendrá que volver a
   clonarlo. Si no te apetece el lío y la clave ya está rotada, puedes dejarlo como está.

4. Activar **secret scanning** y **push protection** en GitHub:
   *Settings → Code security and analysis → Secret scanning*.

## 2. Qué se ha corregido en el código

| Antes | Ahora |
| --- | --- |
| `CORS_ORIGINS="*"` con `allow_credentials=True` (combinación inválida y abierta a cualquier web) | Sin CORS por defecto; solo se activa con orígenes explícitos en `CORS_ORIGINS` |
| `detail=f"...: {str(e)}"` devolvía rutas internas y mensajes del SDK al cliente | Mensajes genéricos al cliente, traza completa solo en los logs |
| Sin `.env.example` ni `.gitignore` para el backend (así se coló el `.env`) | `backend/.env.example` + `.gitignore` que excluye `.env`, `*.mp4` y artefactos |
| `.gitconfig` con la identidad del agente commiteado en el repo | Eliminado |
| `backend/videos/*.mp4` (43 KB) versionado | Eliminado y añadido a `.gitignore` |

## 3. Telemetría de terceros (eliminada)

`frontend/public/index.html` traía, heredado del andamiaje de Emergent, cuatro scripts externos que
se ejecutaban en el navegador de **cualquiera** que abriera la app:

| Script | Qué hacía |
| --- | --- |
| `assets.emergent.sh/scripts/emergent-main.js` | Instrumentación de la plataforma |
| `unpkg.com/rrweb` + `rrweb-recorder…cloudfront.net` | **Grabación de sesión** (movimientos, clics, formularios) |
| `posthog` con `phc_yJW1…` | Analítica de uso enviada a `us.i.posthog.com` |

Se han eliminado todos, junto con el badge «Made with Emergent» y el `@import` de Google Fonts. La
app ya no hace **ninguna petición externa** (verificado con el navegador: cero peticiones fuera del
propio host), así que funciona sin conexión y no manda datos a nadie.

## 4. Riesgos que quedan (por diseño, no son bugs)

- **API sin autenticación.** Cualquiera que alcance el puerto 8000 puede lanzar generaciones y
  consumir tu cuota. Si la vas a publicar, pon delante un proxy con auth básica, un token de API o
  Cloudflare Access.
- **`.env` en disco sin cifrar.** Normal en local; en servidor, usa variables de entorno del
  orquestador (Docker secrets, SSM, Vault…) en lugar de un fichero.
- **Sin límite de tamaño/abuso.** `topic` está acotado a 500 caracteres, pero no hay rate limit por
  IP ni por usuario.

## 5. Buenas prácticas para este repo

- Nunca commitees `backend/.env`: está en `.gitignore`, pero revisa `git status` antes de un `add .`.
- Si una clave aparece en un log, un issue o una captura, considérala comprometida y rótala.
- Ejecuta `ruff check` y `pytest` antes de cada push (lo hace el CI incluido en `.github/workflows/`).
