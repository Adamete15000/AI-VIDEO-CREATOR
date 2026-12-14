"""Smoke test: la app arranca y responde, con las dependencias de IA/video stubbeadas.

Uso: pytest backend/tests -q
"""
import os
import sys
import types

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("EMERGENT_LLM_KEY", "sk-test")

# --- stubs de dependencias no instalables ---
def mod(name, **attrs):
    m = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(m, key, value)
    sys.modules[name] = m
    return m

class FakeChat:
    def __init__(self, **kw): pass
    def with_model(self, *a, **k): return self
    async def send_message(self, msg): return "1. idea uno\n2. idea dos"
class FakeImg:
    def __init__(self, **kw): pass
    async def generate_images(self, **kw): return [b""]
class FakeClip:
    def __init__(self, *a, **k): pass
    def with_duration(self, d): return self
    def with_position(self, p): return self
    def close(self): pass
    def write_videofile(self, *a, **k): pass

mod("moviepy", ImageClip=FakeClip, TextClip=FakeClip, CompositeVideoClip=FakeClip,
    concatenate_videoclips=lambda clips, **k: FakeClip())

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402  (necesita los stubs de arriba)


def test_rutas_existen():
    client = TestClient(server.app)
    r = client.get("/api/")
    assert r.status_code == 200
    assert r.json()["version"] == "1.0.0"

def test_health_responde_aunque_mongo_este_caido():
    client = TestClient(server.app)
    r = client.get("/api/health")
    assert r.status_code in (200, 503)
    body = r.json()
    assert body["mongo"] in ("up", "down")
    assert "providers" in body

def test_validacion_de_platform():
    client = TestClient(server.app)
    r = client.post("/api/videos/create", json={"topic": "x", "platform": "myspace"})
    assert r.status_code == 422  # Literal rechaza plataformas invalidas

def test_validacion_de_aspect_ratio():
    client = TestClient(server.app)
    r = client.post("/api/videos/create", json={"topic": "x", "platform": "tiktok", "aspect_ratio": "4:3"})
    assert r.status_code == 422  # 4:3 no esta soportado; antes se aceptaba en silencio

def test_sin_cors_abierto():
    nombres = [m.cls.__name__ for m in server.app.user_middleware]
    assert "CORSMiddleware" not in nombres  # sin CORS_ORIGINS no se abre la API
