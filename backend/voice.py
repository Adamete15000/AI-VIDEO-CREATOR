"""Voz y subtítulos para los vídeos.

Usa **Edge TTS** (el motor de las voces de Microsoft Edge): gratuito, sin clave
de API y con ~300 voces en 70 idiomas. Es lo mismo que hace MoneyPrinterTurbo,
el generador de shorts más popular de GitHub, y es la diferencia entre un vídeo
que se puede publicar y un pase de diapositivas mudo.

Además de generar el audio, devuelve las marcas de tiempo de cada frase
(`SentenceBoundary`) para poder quemar los subtítulos sincronizados.

Variables de entorno
--------------------
TTS_ENABLED   "1" (por defecto) / "0" para desactivar la voz
TTS_VOICE     voz a usar. Por defecto es-ES-AlvaroNeural
TTS_RATE      velocidad, p. ej. "+10%" o "-5%" (por defecto sin cambios)
TTS_VOLUME    volumen, p. ej. "+0%" (por defecto sin cambios)

Voces habituales:
  es-ES-AlvaroNeural (hombre)   es-ES-ElviraNeural (mujer)
  es-MX-JorgeNeural             es-AR-TomasNeural
  en-US-GuyNeural               en-US-AriaNeural
Lista completa:  edge-tts --list-voices
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List

logger = logging.getLogger(__name__)

TTS_VOICE = os.environ.get("TTS_VOICE", "es-ES-AlvaroNeural")
TTS_RATE = os.environ.get("TTS_RATE", "")
TTS_VOLUME = os.environ.get("TTS_VOLUME", "")


@dataclass
class Cue:
    """Un subtítulo: texto y cuándo se muestra."""

    text: str
    start: float
    end: float


def _disponible() -> bool:
    if os.environ.get("TTS_ENABLED", "1").strip() in ("0", "false", "no"):
        return False
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        logger.info("edge-tts no está instalado: los vídeos saldrán sin voz")
        return False
    return True


AVAILABLE = _disponible()


def describe() -> dict:
    return {"enabled": AVAILABLE, "voice": TTS_VOICE, "engine": "edge-tts"}


async def synthesize(text: str, out_path: Path) -> List[Cue]:
    """Genera el audio de `text` en `out_path` y devuelve los subtítulos.

    Lanza excepción si el motor falla; el llamante decide si degradar a vídeo mudo.
    """
    import edge_tts

    kwargs = {"voice": TTS_VOICE}
    if TTS_RATE:
        kwargs["rate"] = TTS_RATE
    if TTS_VOLUME:
        kwargs["volume"] = TTS_VOLUME

    communicate = edge_tts.Communicate(text, **kwargs)

    cues: List[Cue] = []
    escrito = 0
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with open(out_path, "wb") as audio:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio.write(chunk["data"])
                escrito += len(chunk["data"])
            elif chunk["type"] in ("SentenceBoundary", "WordBoundary"):
                # offset y duration vienen en unidades de 100 ns
                start = chunk["offset"] / 10_000_000
                end = start + chunk["duration"] / 10_000_000
                cues.append(Cue(text=chunk["text"].strip(), start=start, end=end))

    if not escrito:
        raise RuntimeError("Edge TTS no devolvió audio")

    return cues


async def list_voices(locale_prefix: str = "es-") -> List[str]:
    """Voces disponibles para un idioma (útil para el endpoint /api/voices)."""
    import edge_tts

    voces = await edge_tts.list_voices()
    return sorted(
        v["ShortName"] for v in voces if v["ShortName"].startswith(locale_prefix)
    )
