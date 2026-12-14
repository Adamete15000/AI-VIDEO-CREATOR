"""Test de integración del pipeline completo: guion -> imágenes -> mp4.

Usa dobles para el LLM, las imágenes y MongoDB, pero **genera un mp4 real con
MoviePy**, que es la parte más frágil (API de moviepy 2.x, fuentes, numpy).

Es lento (~45 s), así que por defecto se salta:

    RUN_SLOW=1 pytest tests -q
"""

import asyncio
import io
import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_SLOW"),
    reason="test lento: ejecuta con RUN_SLOW=1",
)

pytest.importorskip("moviepy")
pytest.importorskip("PIL")

if getattr(sys.modules.get("moviepy"), "__is_stub__", False):
    pytest.skip("moviepy está stubbeado por test_smoke: instala moviepy de verdad",
                allow_module_level=True)


class _FakeCollection:
    def __init__(self):
        self.docs = {}

    async def update_one(self, flt, update):
        doc = self.docs.setdefault(flt["id"], {"id": flt["id"]})
        doc.update(update.get("$set", {}))


class _FakeDB:
    def __init__(self):
        self.videos = _FakeCollection()


SEGUNDOS_POR_ESCENA = 2.0


def _fijar_voz(monkeypatch, activa: bool, falla: bool = False):
    """Doble de Edge TTS: mp3 real de 2 s, sin red.

    La voz de verdad necesita internet, así que en los tests se sustituye por un
    tono mudo del mismo formato. Lo que se comprueba de verdad es el montaje:
    duración por escena, subtítulos y pista AAC dentro del mp4.
    """
    import voice

    monkeypatch.setattr(voice, "AVAILABLE", activa)

    if not activa:
        return

    async def fake_synthesize(text, out_path):
        if falla:
            raise RuntimeError("Edge TTS sin conexión")

        from moviepy import AudioClip

        out_path.parent.mkdir(parents=True, exist_ok=True)
        clip = AudioClip(lambda t: 0.0 * t, duration=SEGUNDOS_POR_ESCENA, fps=44100)
        try:
            clip.write_audiofile(str(out_path), logger=None)
        finally:
            clip.close()
        return [voice.Cue(text=text, start=0.0, end=SEGUNDOS_POR_ESCENA)]

    monkeypatch.setattr(voice, "synthesize", fake_synthesize)


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    os.environ["MONGO_URL"] = "mongodb://localhost:27017"
    os.environ["DB_NAME"] = "test"
    os.environ["VIDEOS_DIR"] = str(tmp_path)
    os.environ["LLM_API_KEY"] = "sk-test"

    import providers
    import server

    async def fake_chat(system_message, prompt, *, model=None):
        return "\n".join(
            f"[Scene {i}] Descripción de la escena número {i}." for i in range(1, 6)
        )

    async def fake_images(prompt, n=1, *, model=None):
        from PIL import Image

        colores = [(200, 60, 60), (60, 160, 90), (60, 90, 200), (200, 160, 40), (140, 60, 200)]
        salida = []
        for i in range(n):
            buf = io.BytesIO()
            Image.new("RGB", (1280, 720), colores[i % len(colores)]).save(buf, format="PNG")
            salida.append(buf.getvalue())
        return salida

    monkeypatch.setattr(providers, "chat", fake_chat)
    monkeypatch.setattr(providers, "generate_images", fake_images)
    _fijar_voz(monkeypatch, True)

    fake_db = _FakeDB()
    monkeypatch.setattr(server, "db", fake_db)
    # VIDEOS_DIR se resuelve al importar el módulo: hay que redirigirlo también
    monkeypatch.setattr(server, "VIDEOS_DIR", Path(tmp_path))
    return server, fake_db, Path(tmp_path)


def test_pipeline_completo(entorno):
    server, fake_db, videos_dir = entorno

    asyncio.run(
        server.process_video_generation("job-1", "productividad", "tiktok", "9:16")
    )

    doc = fake_db.videos.docs["job-1"]
    assert doc["status"] == "completed", doc.get("error")

    ruta = Path(doc["video_path"])
    assert ruta.exists()
    assert videos_dir in ruta.parents
    assert ruta.stat().st_size > 10_000, "mp4 sospechosamente pequeño"

    from moviepy import VideoFileClip

    # 5 escenas x (2 s de voz + 0,35 s de respiro)
    assert doc.get("has_voice") is True

    clip = VideoFileClip(str(ruta))
    try:
        assert tuple(clip.size) == (1080, 1920), f"formato incorrecto: {clip.size}"
        assert 10 < clip.duration < 13, f"duración inesperada: {clip.duration}"
        assert clip.fps == 24
        # La razón de ser de todo esto: el vídeo tiene que llevar audio
        assert clip.audio is not None, "el mp4 salió mudo"
        assert clip.audio.duration > 9
    finally:
        clip.close()


def test_error_marca_el_job_como_fallido(entorno, monkeypatch):
    server, fake_db, _ = entorno
    import providers

    async def chat_roto(*args, **kwargs):
        raise providers.ProviderError("cuota agotada")

    monkeypatch.setattr(providers, "chat", chat_roto)

    asyncio.run(server.process_video_generation("job-2", "x", "tiktok", "auto"))

    doc = fake_db.videos.docs["job-2"]
    assert doc["status"] == "failed"
    assert "cuota agotada" in doc["error"]


def test_sin_voz_el_video_sale_mudo_pero_completo(entorno, monkeypatch):
    """edge-tts no instalado: degradar a 3 s por imagen, sin romper el job."""
    server, fake_db, _ = entorno
    _fijar_voz(monkeypatch, False)

    asyncio.run(server.process_video_generation("job-3", "x", "tiktok", "9:16"))

    doc = fake_db.videos.docs["job-3"]
    assert doc["status"] == "completed", doc.get("error")
    assert doc.get("has_voice") is False

    from moviepy import VideoFileClip

    clip = VideoFileClip(doc["video_path"])
    try:
        assert 14 < clip.duration < 16, "sin voz deberían ser 3 s por escena"
        assert clip.audio is None
    finally:
        clip.close()


def test_fallo_de_voz_no_tumba_el_video(entorno, monkeypatch):
    """Si Edge TTS no responde (sin red, cuota...) el vídeo sale igual."""
    server, fake_db, _ = entorno
    _fijar_voz(monkeypatch, True, falla=True)

    asyncio.run(server.process_video_generation("job-4", "x", "tiktok", "9:16"))

    doc = fake_db.videos.docs["job-4"]
    assert doc["status"] == "completed", doc.get("error")


def test_subtitulos_se_trocean_en_fragmentos_equilibrados(entorno):
    server, _, _ = entorno
    frase = (
        "Sabías que tu móvil se queda sin batería antes por tres errores "
        "que cometes a diario?"
    )
    trozos = server._split_caption(frase)
    assert len(trozos) == 2
    assert all(len(t) <= 80 for t in trozos)
    assert " ".join(trozos) == frase
    # Nada de colas de dos palabras: los trozos deben ser parecidos
    assert min(len(t) for t in trozos) > 0.5 * max(len(t) for t in trozos)


def test_el_guion_se_parsea_igual_para_imagenes_y_voz(entorno):
    server, _, _ = entorno
    guion = "[Scene 1] Uno.\n[Scene 2] Dos.\n[Scene 3] Tres."
    assert server._scenes_from_script(guion) == ["Uno.", "Dos.", "Tres."]
