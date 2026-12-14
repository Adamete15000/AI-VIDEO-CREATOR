"""Smoke test: la app arranca y responde.

Las dependencias pesadas (moviepy) se stubbean **solo si no están instaladas**,
para que el test corra igual en un runner mínimo.

Uso: pytest tests -q
"""

import os
import sys
import types

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("LLM_API_KEY", "sk-test")


def _stub(name, **attrs):
    """Registra un stub solo si el módulo real no se puede importar.

    Se marca con __is_stub__ para que los tests que necesitan la librería de
    verdad (test_pipeline) puedan saltarse en vez de fallar de forma confusa.
    """
    try:
        __import__(name)
        return
    except ImportError:
        pass
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    module.__is_stub__ = True
    sys.modules[name] = module


class FakeClip:
    def __init__(self, *args, **kwargs):
        pass

    def with_duration(self, duration):
        return self

    def with_position(self, position):
        return self

    def close(self):
        pass

    def write_videofile(self, *args, **kwargs):
        pass


_stub(
    "moviepy",
    ImageClip=FakeClip,
    TextClip=FakeClip,
    CompositeVideoClip=FakeClip,
    AudioFileClip=FakeClip,
    concatenate_videoclips=lambda clips, **kwargs: FakeClip(),
    concatenate_audioclips=lambda clips, **kwargs: FakeClip(),
)

import server  # noqa: E402, I001  (necesita los stubs de arriba)
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(server.app)


def test_rutas_existen():
    response = client.get("/api/")
    assert response.status_code == 200
    assert response.json()["version"] == "1.0.0"


def test_health_responde_aunque_mongo_este_caido():
    response = client.get("/api/health")
    # Sin MongoDB disponible devuelve 503; lo importante es que conteste y no reviente
    assert response.status_code in (200, 503)
    body = response.json()
    assert body["mongo"] in ("up", "down")
    assert "providers" in body


def test_validacion_de_platform():
    response = client.post("/api/videos/create", json={"topic": "x", "platform": "myspace"})
    assert response.status_code == 422  # Literal rechaza plataformas inválidas


def test_validacion_de_aspect_ratio():
    response = client.post(
        "/api/videos/create",
        json={"topic": "x", "platform": "tiktok", "aspect_ratio": "4:3"},
    )
    assert response.status_code == 422  # 4:3 no está soportado; antes se aceptaba en silencio


def test_sin_cors_abierto():
    nombres = [m.cls.__name__ for m in server.app.user_middleware]
    assert "CORSMiddleware" not in nombres  # sin CORS_ORIGINS no se abre la API


def test_health_expone_el_estado_de_los_proveedores():
    body = client.get("/api/health").json()
    assert body["providers"]["text"]["configured"] is True
    assert "model" in body["providers"]["images"]


def test_health_informa_de_la_voz():
    """/api/health debe decir si hay voz, para no adivinar por qué un vídeo sale mudo."""
    payload = client.get("/api/health").json()
    assert "voice" in payload
    assert set(payload["voice"]) >= {"enabled", "voice", "engine"}


def test_voices_endpoint_responde():
    """El endpoint de voces contesta siempre, con o sin edge-tts instalado."""
    r = client.get("/api/voices?lang=es")
    assert r.status_code == 200
    data = r.json()
    assert "enabled" in data and "current" in data
    if data["enabled"]:
        assert isinstance(data.get("voices"), list)
    else:
        assert "hint" in data
