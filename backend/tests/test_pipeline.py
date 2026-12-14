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

    clip = VideoFileClip(str(ruta))
    try:
        assert tuple(clip.size) == (1080, 1920), f"formato incorrecto: {clip.size}"
        assert 14 < clip.duration < 16, f"duración inesperada: {clip.duration}"
        assert clip.fps == 24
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
