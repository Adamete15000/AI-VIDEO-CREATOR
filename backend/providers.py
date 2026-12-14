"""Capa de proveedores de IA.

El repo original usaba `emergentintegrations`, un paquete privado de Emergent que
**no está publicado en PyPI**. Eso hacía que `pip install -r requirements.txt`
fallara en cualquier máquina y que el proyecto solo arrancase dentro de su
plataforma. Aquí se sustituye por clientes estándar:

  * texto    -> `openai` (compatible con OpenAI, Groq, Together, OpenRouter,
                Ollama, vLLM... basta con cambiar LLM_BASE_URL)
  * imágenes -> `google-genai` (Imagen). Opcional: si no hay clave, el creador
                de vídeo usa sus imágenes de relleno.

Variables de entorno
--------------------
LLM_API_KEY / OPENAI_API_KEY   clave del proveedor de texto
LLM_BASE_URL                   por defecto https://api.openai.com/v1
LLM_MODEL                      por defecto gpt-4o-mini

IMAGE_API_KEY / GOOGLE_API_KEY clave de Google AI Studio
IMAGE_MODEL                    por defecto imagen-3.0-generate-002
"""

from __future__ import annotations

import logging
import os
from typing import List, Optional

logger = logging.getLogger(__name__)


# ==================== Configuración ====================

def _env(*names: str, default: str = "") -> str:
    """Devuelve el primer valor no vacío entre varias variables."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return default


LLM_API_KEY = _env("LLM_API_KEY", "OPENAI_API_KEY", "EMERGENT_LLM_KEY")
LLM_BASE_URL = _env("LLM_BASE_URL", default="https://api.openai.com/v1")
LLM_MODEL = _env("LLM_MODEL", default="gpt-4o-mini")

IMAGE_API_KEY = _env("IMAGE_API_KEY", "GOOGLE_API_KEY")
IMAGE_MODEL = _env("IMAGE_MODEL", default="imagen-3.0-generate-002")
IMAGE_BASE_URL = _env("IMAGE_API_BASE_URL")  # solo para Imagen vía Vertex/proxy


class ProviderError(RuntimeError):
    """Error de configuración o de llamada a un proveedor de IA."""


# ==================== Texto ====================

def text_available() -> bool:
    return bool(LLM_API_KEY)


async def chat(system_message: str, prompt: str, *, model: Optional[str] = None) -> str:
    """Envía un prompt al modelo de texto y devuelve la respuesta en crudo."""
    if not LLM_API_KEY:
        raise ProviderError(
            "No hay clave de texto configurada (LLM_API_KEY / OPENAI_API_KEY)."
        )

    try:
        from openai import AsyncOpenAI
    except ImportError as exc:  # pragma: no cover
        raise ProviderError("Falta el paquete `openai`. Ejecuta pip install -r requirements.txt") from exc

    client = AsyncOpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)
    try:
        response = await client.chat.completions.create(
            model=model or LLM_MODEL,
            messages=[
                {"role": "system", "content": system_message},
                {"role": "user", "content": prompt},
            ],
        )
    except Exception as exc:
        # No se propaga el mensaje original al cliente HTTP: puede incluir la clave.
        logger.exception("Fallo llamando al proveedor de texto")
        raise ProviderError(f"El proveedor de texto devolvió un error: {type(exc).__name__}") from exc
    finally:
        await client.close()

    if not response.choices:
        raise ProviderError("El proveedor de texto devolvió una respuesta vacía.")
    return (response.choices[0].message.content or "").strip()


# ==================== Imágenes ====================

def images_available() -> bool:
    return bool(IMAGE_API_KEY)


async def generate_images(prompt: str, n: int = 1, *, model: Optional[str] = None) -> List[bytes]:
    """Genera `n` imágenes para un prompt. Devuelve bytes PNG/JPEG."""
    if not IMAGE_API_KEY:
        return []

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:  # pragma: no cover
        raise ProviderError("Falta el paquete `google-genai`.") from exc

    client = genai.Client(api_key=IMAGE_API_KEY)
    try:
        response = await client.aio.models.generate_images(
            model=model or IMAGE_MODEL,
            prompt=prompt,
            config=types.GenerateImagesConfig(number_of_images=n),
        )
    except Exception as exc:
        logger.warning(f"Fallo generando imagen ({type(exc).__name__}): {str(exc)[:200]}")
        return []

    images: List[bytes] = []
    for generated in getattr(response, "generated_images", None) or []:
        data = getattr(getattr(generated, "image", None), "image_bytes", None)
        if data:
            images.append(data)
    return images


def describe() -> dict:
    """Resumen sin secretos, para /api/health."""
    return {
        "text": {"configured": text_available(), "model": LLM_MODEL, "base_url": LLM_BASE_URL},
        "images": {"configured": images_available(), "model": IMAGE_MODEL},
    }
