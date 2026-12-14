import asyncio
import io
import logging
import os
import re
import shutil
import subprocess
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Literal, Optional

import numpy as np
from dotenv import load_dotenv
from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from motor.motor_asyncio import AsyncIOMotorClient

# Import video processing
from moviepy import AudioClip, AudioFileClip, ImageClip, concatenate_audioclips
from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.cors import CORSMiddleware

# Capa propia de proveedores de IA (sustituye a emergentintegrations)
import providers

# Voz y subtítulos (Edge TTS: gratis y sin clave de API)
import voice

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')


def _require_env(name: str) -> str:
    """Lee una variable obligatoria y falla con un mensaje claro si falta."""
    value = os.environ.get(name, '').strip()
    if not value:
        raise RuntimeError(
            f"Falta la variable de entorno {name}. "
            f"Copia backend/.env.example a backend/.env y rellénala."
        )
    return value


# MongoDB connection
mongo_url = _require_env('MONGO_URL')
client = AsyncIOMotorClient(mongo_url, serverSelectionTimeoutMS=5000)
DB_NAME = os.environ.get('DB_NAME', 'video_automation_db')
db = client[DB_NAME]

# Configure logging
logging.basicConfig(
    level=os.environ.get('LOG_LEVEL', 'INFO').upper(),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Videos directory: fuera del árbol de código por defecto para no ensuciar el repo
VIDEOS_DIR = Path(os.environ.get('VIDEOS_DIR', ROOT_DIR / 'videos')).resolve()
VIDEOS_DIR.mkdir(parents=True, exist_ok=True)

# Un job que lleve más de esto "generating" se considera colgado
STUCK_JOB_TIMEOUT_MINUTES = int(os.environ.get('STUCK_JOB_TIMEOUT_MINUTES', '30'))

# Fuentes habituales en Linux/Mac/Windows. 'Arial' no existe en la mayoría de
# contenedores, y TextClip fallaba silenciosamente (se perdía el rótulo).
_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)


def _resolve_font() -> Optional[str]:
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


FONT_PATH = _resolve_font()
if FONT_PATH is None:
    logger.warning("No se ha encontrado ninguna fuente TTF: los vídeos irán sin rótulo")


def _composition_hint(aspect_ratio: str) -> str:
    """Traduce el formato del vídeo a una pista que el modelo de imagen entiende.

    Sin esto las imágenes llegan con el encuadre que le apetezca al modelo y el
    vídeo queda con bandas negras (letterbox) al forzar el formato final.
    """
    return {
        "9:16": "vertical 9:16, subject centered, space at top for text",
        "16:9": "wide horizontal 16:9, cinematic framing",
        "1:1": "square 1:1, centered subject",
    }.get(aspect_ratio, "balanced")


def _scenes_from_script(script: str) -> List[str]:
    """Devuelve el texto de narración de cada escena, sin el rótulo "[Scene N]".

    Se usa tanto para los prompts de imagen como para la voz, así que ambos
    van siempre en el mismo orden y el subtítulo cuadra con su imagen.
    """
    scenes = []
    for line in script.split('\n'):
        if '[Scene' in line or line.strip().startswith('Scene'):
            text = re.sub(r'\[\s*scene\s*\d+\s*\]', '', line, flags=re.I)
            text = re.sub(r'^\s*scene\s*\d+\s*[:\-.)]?\s*', '', text, flags=re.I)
            text = text.strip().strip('"').strip()
            if text:
                scenes.append(text)
    return scenes


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> List[str]:
    """Parte el texto en líneas que quepan en `max_width`."""
    lines, current = [], ''
    for word in text.split():
        probe = f'{current} {word}'.strip()
        if draw.textlength(probe, font=font) <= max_width or not current:
            current = probe
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _split_caption(text: str, max_chars: int = 80) -> List[str]:
    """Trocea un subtítulo largo en fragmentos que caben en 3 líneas.

    Sin esto una frase de 120 caracteres se recorta a mitad ("...cometes a") o
    se sale del lienzo. Cada fragmento recibe después el tiempo proporcional a
    su longitud, así el texto cambia al ritmo de la voz.
    """
    words = text.split()
    if not words:
        return ['']

    # Troceado equilibrado: en vez de llenar hasta max_chars y dejar una cola de
    # dos palabras (que parpadea medio segundo), se reparte en N fragmentos de
    # longitud parecida.
    parts = max(1, -(-len(text) // max_chars))
    target = len(text) / parts

    chunks: List[str] = []
    current: List[str] = []
    for word in words:
        current.append(word)
        if len(chunks) < parts - 1 and len(' '.join(current)) >= target:
            chunks.append(' '.join(current))
            current = []
    if current:
        chunks.append(' '.join(current))
    return chunks


def _draw_caption(img: Image.Image, text: str) -> None:
    """Quema el subtítulo en la imagen, estilo short de TikTok/Reels.

    Como la imagen es fija, el subtítulo se dibuja una sola vez sobre el bitmap:
    no hay ni un clip extra por escena, que es lo que antes agotaba la memoria.
    """
    if not FONT_PATH or not text:
        return
    try:
        font = ImageFont.truetype(FONT_PATH, 58)
    except OSError as e:
        logger.warning(f"No se pudo cargar la fuente {FONT_PATH}: {e}")
        return

    draw = ImageDraw.Draw(img)
    lines = _wrap_text(draw, text, font, int(img.width * 0.86))[:3]
    if not lines:
        return

    stroke = 6
    line_h = int(font.size * 1.28)
    block_h = line_h * len(lines)
    # Zona baja pero por encima de los botones de la interfaz de TikTok/Reels
    top = img.height - block_h - int(img.height * 0.14)
    left = int(img.width * 0.07)

    # Banda semitransparente: el blanco con contorno se lee, pero sobre una foto
    # clara el contorno solo no basta.
    overlay = Image.new('RGBA', img.size, (0, 0, 0, 0))
    ImageDraw.Draw(overlay).rounded_rectangle(
        [left - 28, top - 22, img.width - left + 28, top + block_h + 22],
        radius=30, fill=(0, 0, 0, 130),
    )
    img.paste(Image.alpha_composite(img.convert('RGBA'), overlay).convert('RGB'))

    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        _, _, w, _ = draw.textbbox((0, 0), line, font=font, stroke_width=stroke)
        x = (img.width - w) // 2
        draw.text((x, top + i * line_h), line, font=font, fill='white',
                  stroke_width=stroke, stroke_fill='black')


def _audio_duration(path: Path) -> float:
    clip = AudioFileClip(str(path))
    try:
        return float(clip.duration or 0.0)
    finally:
        clip.close()


def _draw_scene_label(img: Image.Image, number: int) -> None:
    """Escribe "Scene N" sobre la imagen, en el propio bitmap.

    Antes se hacía con TextClip + CompositeVideoClip, que duplicaba la memoria
    por escena (~100 MB a 1080x1920) hasta reventar el proceso con 5 escenas.
    Dibujar con Pillow cuesta una fracción y no añade clips al compositor.
    """
    if not FONT_PATH:
        return
    try:
        font = ImageFont.truetype(FONT_PATH, 50)
    except OSError as e:
        logger.warning(f"No se pudo cargar la fuente {FONT_PATH}: {e}")
        return

    draw = ImageDraw.Draw(img)
    text = f"Scene {number}"
    # Centrado en horizontal, a 50 px del borde superior, con contorno para que
    # se lea sobre cualquier fondo.
    left, _, right, _ = draw.textbbox((0, 0), text, font=font, stroke_width=2)
    x = (img.width - (right - left)) // 2 - left
    draw.text((x, 50), text, font=font, fill='white', stroke_width=2, stroke_fill='black')


async def _fail_stuck_videos() -> int:
    """Marca como fallidos los jobs que quedaron a medias (p. ej. tras un reinicio)."""
    cutoff = (datetime.now(timezone.utc)
              - timedelta(minutes=STUCK_JOB_TIMEOUT_MINUTES)).isoformat()
    result = await db.videos.update_many(
        {"status": {"$in": ["queued", "generating"]}, "created_at": {"$lt": cutoff}},
        {"$set": {
            "status": "failed",
            "error": "La generación se interrumpió (reinicio del servicio o timeout).",
        }},
    )
    if result.modified_count:
        logger.warning(f"Marcados {result.modified_count} vídeos colgados como fallidos")
    return result.modified_count


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Arrancando API. Vídeos en {VIDEOS_DIR}")
    try:
        await client.admin.command('ping')
        logger.info(f"MongoDB conectado (db={DB_NAME})")
        await _fail_stuck_videos()
    except Exception as e:  # pragma: no cover - solo diagnóstico de arranque
        logger.error(f"No se pudo conectar a MongoDB: {e}")
    yield
    client.close()
    logger.info("MongoDB cerrado")


# Create the main app without a prefix
app = FastAPI(title="Video Automation API", version="1.0.0", lifespan=lifespan)

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")


# ==================== Models ====================

class IdeaGenerateRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=500)
    platform: Literal["general", "instagram", "tiktok", "youtube"] = "general"

class IdeaResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    topic: str
    platform: str
    ideas: List[str]
    timestamp: datetime

class VideoCreateRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=500)
    platform: Literal["instagram", "tiktok", "youtube"]
    aspect_ratio: Literal["auto", "9:16", "16:9", "1:1"] = "auto"

class VideoResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    title: str
    topic: str
    platform: str
    aspect_ratio: str
    status: str  # generating, completed, failed
    script: Optional[str] = None
    video_path: Optional[str] = None
    error: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime] = None


# ==================== Video Generation Service ====================

FPS = int(os.environ.get('VIDEO_FPS', '24'))

# Silencio entre escenas: sin él las frases se pisan y suena a metralleta.
SCENE_PADDING = float(os.environ.get('SCENE_PADDING', '0.35'))


def _ffmpeg() -> str:
    """Binario de ffmpeg que trae imageio-ffmpeg: no hace falta instalarlo aparte."""
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def _render_final(parts: List[Path], out_path: Path,
                  audio_file: Optional[Path] = None) -> None:
    """Une los segmentos y pega el audio en una sola pasada de ffmpeg.

    `-c copy` al unir se comía ~5 fotogramas en cada empalme (el vídeo acababa
    1,9 s más corto que la voz). Recomprimir una vez lo deja exacto, admite el
    audio en la misma pasada y permite `+faststart`, que es lo que hace que el
    mp4 empiece a reproducirse en el navegador sin descargarlo entero.
    """
    if not parts:
        raise RuntimeError("No hay segmentos que unir")

    list_file = out_path.parent / f"concat_{out_path.stem}.txt"
    list_file.write_text(
        "\n".join("file '" + str(p.resolve()).replace("'", "'\\''") + "'" for p in parts) + "\n",
        encoding="utf-8",
    )

    cmd = [_ffmpeg(), "-y", "-loglevel", "error",
           "-f", "concat", "-safe", "0", "-i", str(list_file)]
    if audio_file is not None:
        # `-c:a copy` y no recodificar: recomprimir el aac junto a -shortest
        # disparaba el pico de memoria a ~850 MB y el contenedor mataba ffmpeg.
        cmd += ["-i", str(audio_file), "-map", "0:v:0", "-map", "1:a:0",
                "-c:a", "copy", "-shortest"]
    else:
        cmd += ["-map", "0:v:0"]

    # `veryfast` + 2 hilos: son imágenes fijas, no se nota en calidad y el pico
    # baja a ~310 MB (con `medium` eran 520 MB, y en 2 GB de RAM se nota).
    cmd += ["-c:v", "libx264", "-crf", "22", "-preset", "veryfast", "-threads", "2",
            "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-movflags", "+faststart", str(out_path)]

    result = subprocess.run(cmd, capture_output=True, text=True)
    list_file.unlink(missing_ok=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg no pudo montar el vídeo: {result.stderr[-400:]}")


def _build_audio_track(audio_paths: Optional[List[Path]], duration: float,
                       work_dir: Path) -> Optional[Path]:
    """Concatena la voz de las escenas y, si hay MUSIC_FILE, mezcla la música."""
    pieces = [AudioFileClip(str(p)) for p in (audio_paths or []) if Path(p).exists()]
    music_file = os.environ.get('MUSIC_FILE', '').strip()
    has_music = bool(music_file) and Path(music_file).exists()

    if not pieces and not has_music:
        return None

    # El mismo silencio que se añade a cada escena en el vídeo: si falta aquí,
    # la voz se va quedando atrás y al final el vídeo acaba antes que ella.
    if pieces and SCENE_PADDING > 0:
        con_pausas = []
        for piece in pieces:
            con_pausas.append(piece)
            con_pausas.append(
                AudioClip(lambda t: np.zeros(2), duration=SCENE_PADDING, fps=44100)
            )
        track = concatenate_audioclips(con_pausas)
    elif pieces:
        track = concatenate_audioclips(pieces)
    else:
        track = None
    if has_music:
        try:
            from moviepy import CompositeAudioClip, afx

            music = AudioFileClip(music_file).with_effects([
                afx.AudioLoop(duration=duration),
                afx.MultiplyVolume(float(os.environ.get('MUSIC_VOLUME', '0.12'))),
            ])
            track = CompositeAudioClip([track, music]) if track is not None else music
        except Exception as e:
            logger.warning(f"No se pudo añadir la música de fondo: {e}")

    if track is None:
        return None

    out = work_dir / "audio.m4a"
    track.write_audiofile(str(out), codec='aac', logger=None)
    for piece in pieces:
        piece.close()
    return out


class VideoGenerationService:
    def __init__(self):
        if not providers.text_available():
            logger.warning(
                "Sin clave de texto (LLM_API_KEY): /api/ideas/generate y /api/videos/create fallarán."
            )
        if not providers.images_available():
            logger.warning(
                "Sin clave de imágenes (GOOGLE_API_KEY): los vídeos usarán imágenes de relleno."
            )
    
    async def generate_script(self, topic: str, platform: str, aspect_ratio: str) -> str:
        """Generate video script with the configured LLM."""
        try:
            duration_map = {
                "instagram": "15-30 seconds",
                "tiktok": "15-60 seconds",
                "youtube": "30-60 seconds"
            }
            duration = duration_map.get(platform, "30 seconds")
            
            prompt = f"""Create a compelling {duration} video script about: {topic}

Platform: {platform.upper()}
Format requirements:
- Hook viewers in the first 3 seconds
- Use clear, conversational language
- Include 4-6 key scenes/segments
- Each scene should be visually descriptive
- End with a call-to-action

Provide the script in this format:
[Scene 1] Description and narration
[Scene 2] Description and narration
...

Keep it engaging and platform-appropriate!"""
            
            response = await providers.chat(
                "You are a professional video script writer for social media. "
                "Create engaging, viral-worthy scripts.",
                prompt,
            )

            logger.info(f"Generated script for topic: {topic}")
            return response
            
        except Exception as e:
            logger.error(f"Script generation failed: {e}")
            raise Exception(f"Failed to generate script: {e}") from e
    
    async def generate_images(self, script: str, count: int = 5,
                             aspect_ratio: str = "auto") -> List[bytes]:
        """Generate images for each scene (Imagen if configured, fallback otherwise)."""
        try:
            # Texto de narración de cada escena (mismo parser que usa la voz)
            scenes = _scenes_from_script(script)

            # Generate prompts for each scene
            prompts = []
            for scene_text in scenes[:count]:
                prompt = (
                    f"Cinematic, high-quality image: {scene_text[:200]}, "
                    f"{_composition_hint(aspect_ratio)} composition, "
                    "vibrant colors, professional photography"
                )
                prompts.append(prompt)
            
            # If we don't have enough scenes, create generic prompts
            while len(prompts) < count:
                prompts.append("Abstract colorful background, modern design, vibrant, professional")
            
            # Generate images
            images = []
            for prompt in prompts[:count]:
                try:
                    image_bytes_list = await providers.generate_images(prompt, n=1)
                    if image_bytes_list:
                        images.append(image_bytes_list[0])
                    await asyncio.sleep(0.5)  # Rate limiting
                except Exception as e:
                    logger.error(f"Image generation failed for prompt: {prompt[:50]}... - {e}")
                    # Create fallback image
                    images.append(self._create_fallback_image())
            
            logger.info(f"Generated {len(images)} images")
            return images
            
        except Exception as e:
            logger.error(f"Image generation failed: {e}")
            raise Exception(f"Failed to generate images: {e}") from e
    
    def _create_fallback_image(self, width=1920, height=1080) -> bytes:
        """Create a colorful fallback image"""
        img = Image.new('RGB', (width, height), color=(100, 150, 200))
        draw = ImageDraw.Draw(img)
        
        # Add gradient-like effect
        for i in range(0, height, 20):
            color = (80 + i // 20, 120 + i // 15, 180 + i // 10)
            draw.rectangle([0, i, width, i + 20], fill=color)
        
        # Save to bytes
        img_byte_arr = io.BytesIO()
        img.save(img_byte_arr, format='PNG')
        return img_byte_arr.getvalue()
    
    def create_video(self, video_id: str, script: str, images: List[bytes],
                    aspect_ratio: str, platform: str,
                    durations: Optional[List[float]] = None,
                    subtitles: Optional[List[str]] = None,
                    audio_paths: Optional[List[Path]] = None) -> str:
        """Monta el vídeo: imágenes + subtítulos quemados + voz.

        `durations` y `subtitles` vienen de la voz: cada escena dura lo que dura
        su frase, así el subtítulo no se desincroniza. Sin voz se mantienen los
        3 s fijos por imagen y el vídeo sale mudo (degradación, no error).

        El render va **por segmentos**: cada trozo de subtítulo se codifica a su
        propio mp4 y al final se unen sin recomprimir (`ffmpeg -c copy`). Montar
        los 5 clips a la vez en memoria se comía ~1 GB y el proceso moría por OOM
        en contenedores de 2 GB; así el pico es el de un solo fotograma.
        """
        parts_dir = VIDEOS_DIR / f"{video_id}_parts"
        try:
            # Determine video dimensions based on aspect ratio
            if aspect_ratio == "auto":
                if platform in ["instagram", "tiktok"]:
                    aspect_ratio = "9:16"
                elif platform == "youtube":
                    aspect_ratio = "16:9"
                else:
                    aspect_ratio = "16:9"

            dimensions = {
                "9:16": (1080, 1920),
                "16:9": (1920, 1080),
                "1:1": (1080, 1080)
            }
            width, height = dimensions.get(aspect_ratio, (1920, 1080))

            parts_dir.mkdir(parents=True, exist_ok=True)
            parts: List[Path] = []
            total_duration = 0.0
            default_duration = 3.0  # sin voz: 3 s por imagen

            for i, img_bytes in enumerate(images):
                duration = default_duration
                if durations and i < len(durations):
                    duration = max(1.5, float(durations[i]))

                # Cargar y encajar la imagen en el lienzo final (una vez por escena).
                # "Cover" (recortar) en vez de "contain" (bandas): un short con
                # franjas negras a los lados parece un error de montaje.
                img = Image.open(io.BytesIO(img_bytes)).convert('RGB')
                base_img = ImageOps.fit(
                    img, (width, height),
                    method=Image.Resampling.LANCZOS,
                    centering=(0.5, 0.5),
                )
                img.close()

                caption = subtitles[i] if subtitles and i < len(subtitles) else None
                if not caption:
                    _draw_scene_label(base_img, i + 1)
                    chunks = [(None, max(1, round(duration * FPS)))]
                else:
                    # Un segmento por fragmento, con tiempo proporcional a su
                    # longitud: el subtítulo avanza al ritmo de la voz.
                    # Los tiempos van en fotogramas enteros y suman exactamente
                    # los de la escena; si no, cada redondeo recorta un poco y el
                    # vídeo acaba casi 2 s más corto que la voz.
                    trozos = _split_caption(caption)
                    total_chars = sum(len(c) for c in trozos) or 1
                    total_frames = max(1, round(duration * FPS))
                    chunks = []
                    acumulado = 0
                    for idx, chunk in enumerate(trozos):
                        if idx == len(trozos) - 1:
                            frames = total_frames - acumulado
                        else:
                            frames = round(total_frames * len(chunk) / total_chars)
                            restantes = len(trozos) - idx - 1
                            frames = max(1, min(frames, total_frames - acumulado - restantes))
                        acumulado += frames
                        chunks.append((chunk, frames))

                for j, (chunk, frames) in enumerate(chunks):
                    share = frames / FPS
                    frame = base_img.copy()
                    if chunk:
                        _draw_caption(frame, chunk)
                    segment = parts_dir / f"{i:02d}_{j:02d}.mp4"
                    clip = ImageClip(np.array(frame)).with_duration(share)
                    try:
                        clip.write_videofile(
                            str(segment),
                            fps=FPS,
                            codec='libx264',
                            preset='medium',
                            threads=2,
                            audio=False,
                            ffmpeg_params=['-crf', '16'],  # luego hay otra pasada
                            logger=None,
                        )
                    finally:
                        clip.close()
                    del frame
                    parts.append(segment)
                    total_duration += share

                del base_img

            # Unir segmentos y pegarle la pista de audio
            video_path = VIDEOS_DIR / f"{video_id}.mp4"
            audio_file = _build_audio_track(audio_paths, total_duration, parts_dir)
            _render_final(parts, video_path, audio_file)

            logger.info(f"Video created: {video_path} ({total_duration:.1f}s)")
            return str(video_path)

        except Exception as e:
            logger.error(f"Video creation failed: {e}")
            raise Exception(f"Failed to create video: {e}") from e
        finally:
            # Los segmentos intermedios pueden ocupar cientos de MB
            shutil.rmtree(parts_dir, ignore_errors=True)


async def _voice_over(video_id: str, script: str):
    """Narra el guion escena a escena y devuelve (duraciones, subtítulos, mp3s).

    Una llamada a Edge TTS por escena en vez de una sola para todo el guion:
    así cada imagen dura exactamente lo que dura su frase y el subtítulo queda
    sincronizado sin necesidad de alinear marcas de tiempo globales.
    """
    scenes = _scenes_from_script(script)
    if not scenes:
        scenes = [script.strip()[:400]] if script.strip() else []

    audio_dir = VIDEOS_DIR / f"{video_id}_audio"
    durations: List[float] = []
    subtitles: List[str] = []
    paths: List[Path] = []

    for i, text in enumerate(scenes[:5]):
        path = audio_dir / f"{i:02d}.mp3"
        cues = await voice.synthesize(text, path)
        duration = _audio_duration(path)
        if duration <= 0:
            raise RuntimeError(f"El audio de la escena {i + 1} salió vacío")

        durations.append(round(duration + SCENE_PADDING, 3))
        subtitles.append(" ".join(c.text for c in cues).strip() or text)
        paths.append(path)

    logger.info(f"Voz generada: {len(paths)} escenas con {voice.TTS_VOICE}")
    return durations, subtitles, paths


video_service = VideoGenerationService()


# ==================== Background Tasks ====================

async def process_video_generation(video_id: str, topic: str, platform: str, aspect_ratio: str):
    """Background task to generate video"""
    try:
        logger.info(f"Starting video generation for {video_id}")
        
        # Update status to generating
        await db.videos.update_one(
            {"id": video_id},
            {"$set": {"status": "generating"}}
        )
        
        # Generate script
        script = await video_service.generate_script(topic, platform, aspect_ratio)
        await db.videos.update_one(
            {"id": video_id},
            {"$set": {"script": script}}
        )
        
        # Generate images
        images = await video_service.generate_images(script, count=5, aspect_ratio=aspect_ratio)
        
        # Voz + subtítulos (Edge TTS: gratis y sin clave de API)
        durations = None
        subtitles = None
        audio_paths: List[Path] = []
        if voice.AVAILABLE:
            try:
                durations, subtitles, audio_paths = await _voice_over(video_id, script)
                await db.videos.update_one(
                    {"id": video_id}, {"$set": {"voice": voice.TTS_VOICE}}
                )
            except Exception:
                # Sin red o sin el paquete instalado el vídeo debe salir igual:
                # mudo, pero vídeo. Nunca fallar por un extra opcional.
                logger.exception(f"La voz falló para {video_id}; se genera sin audio")
                durations, subtitles, audio_paths = None, None, []

        # Create video (runs in thread pool)
        loop = asyncio.get_event_loop()
        video_path = await loop.run_in_executor(
            None,
            video_service.create_video,
            video_id,
            script,
            images,
            aspect_ratio,
            platform,
            durations,
            subtitles,
            audio_paths
        )

        # Update status to completed
        await db.videos.update_one(
            {"id": video_id},
            {"$set": {
                "status": "completed",
                "video_path": video_path,
                "has_voice": bool(audio_paths),
                "completed_at": datetime.now(timezone.utc).isoformat()
            }}
        )

        # Limpieza de los mp3 intermedios
        for path in audio_paths:
            try:
                path.unlink()
            except OSError:
                pass
        if audio_paths:
            try:
                audio_paths[0].parent.rmdir()
            except OSError:
                pass
        
        logger.info(f"Video generation completed for {video_id}")
        
    except Exception as e:
        logger.error(f"Video generation failed for {video_id}: {e}")
        await db.videos.update_one(
            {"id": video_id},
            {"$set": {
                "status": "failed",
                "error": str(e)
            }}
        )


# ==================== API Routes ====================

@api_router.get("/")
async def root():
    return {"message": "Video Automation API", "version": "1.0.0"}

@api_router.post("/ideas/generate", response_model=IdeaResponse)
async def generate_ideas(request: IdeaGenerateRequest):
    """Generate content ideas with the configured LLM."""
    try:
        platform_context = ""
        if request.platform != "general":
            platform_context = f" specifically for {request.platform.upper()}"
        
        prompt = f"""Generate 8 creative video content ideas about: {request.topic}{platform_context}

Each idea should be:
- Unique and engaging
- Suitable for short-form video content
- Viral-worthy and attention-grabbing

Format: Return ONLY the ideas as a numbered list (1-8), one idea per line."""
        
        response = await providers.chat(
            "You are a creative social media content strategist.", prompt
        )

        # Parse ideas from response
        ideas = []
        for line in response.split('\n'):
            line = line.strip()
            if line and (line[0].isdigit() or line.startswith('-') or line.startswith('•')):
                # Remove numbering and bullets
                idea = line.lstrip('0123456789.-•) ').strip()
                if idea:
                    ideas.append(idea)
        
        # Create idea document
        idea_doc = {
            "id": str(uuid.uuid4()),
            "topic": request.topic,
            "platform": request.platform,
            "ideas": ideas[:8],
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
        # Save to database
        await db.ideas.insert_one(idea_doc)
        
        # Convert timestamp back to datetime for response
        idea_doc['timestamp'] = datetime.fromisoformat(idea_doc['timestamp'])
        
        return IdeaResponse(**idea_doc)
        
    except Exception:
        logger.exception("Idea generation failed")
        raise HTTPException(
            status_code=500,
            detail="No se pudieron generar las ideas. Revisa los logs del servidor.",
        ) from None

@api_router.post("/videos/create", response_model=VideoResponse)
async def create_video(request: VideoCreateRequest, background_tasks: BackgroundTasks):
    """Create a video (starts background job)"""
    try:
        video_id = str(uuid.uuid4())
        
        # Create video document
        video_doc = {
            "id": video_id,
            "title": f"Video about {request.topic}",
            "topic": request.topic,
            "platform": request.platform,
            "aspect_ratio": request.aspect_ratio,
            "status": "queued",
            "script": None,
            "video_path": None,
            "error": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None
        }
        
        # Save to database
        await db.videos.insert_one(video_doc)
        
        # Start background task
        background_tasks.add_task(
            process_video_generation,
            video_id,
            request.topic,
            request.platform,
            request.aspect_ratio
        )
        
        # Convert timestamp for response
        video_doc['created_at'] = datetime.fromisoformat(video_doc['created_at'])
        
        return VideoResponse(**video_doc)
        
    except Exception:
        logger.exception("Video creation failed")
        raise HTTPException(
            status_code=500,
            detail="No se pudo encolar el vídeo. Revisa los logs del servidor.",
        ) from None

@api_router.get("/videos", response_model=List[VideoResponse])
async def list_videos():
    """List all videos"""
    try:
        videos = await db.videos.find({}, {"_id": 0}).sort("created_at", -1).to_list(100)
        
        # Convert ISO strings back to datetime
        for video in videos:
            if isinstance(video['created_at'], str):
                video['created_at'] = datetime.fromisoformat(video['created_at'])
            if video.get('completed_at') and isinstance(video['completed_at'], str):
                video['completed_at'] = datetime.fromisoformat(video['completed_at'])
        
        return [VideoResponse(**video) for video in videos]
        
    except Exception:
        logger.exception("Failed to list videos")
        raise HTTPException(status_code=500, detail="No se pudo listar los vídeos.") from None

@api_router.get("/videos/{video_id}", response_model=VideoResponse)
async def get_video(video_id: str):
    """Get video details"""
    try:
        video = await db.videos.find_one({"id": video_id}, {"_id": 0})
        
        if not video:
            raise HTTPException(status_code=404, detail="Video not found")
        
        # Convert ISO strings back to datetime
        if isinstance(video['created_at'], str):
            video['created_at'] = datetime.fromisoformat(video['created_at'])
        if video.get('completed_at') and isinstance(video['completed_at'], str):
            video['completed_at'] = datetime.fromisoformat(video['completed_at'])
        
        return VideoResponse(**video)
        
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to get video")
        raise HTTPException(status_code=500, detail="No se pudo obtener el vídeo.") from None

@api_router.get("/videos/{video_id}/download")
async def download_video(video_id: str):
    """Download video file"""
    try:
        video = await db.videos.find_one({"id": video_id}, {"_id": 0})
        
        if not video:
            raise HTTPException(status_code=404, detail="Video not found")
        
        if video['status'] != 'completed':
            raise HTTPException(status_code=400, detail=f"Video is not ready (status: {video['status']})")
        
        if not video.get('video_path'):
            raise HTTPException(status_code=404, detail="Video file not found")
        
        video_path = Path(video['video_path'])
        
        if not video_path.exists():
            raise HTTPException(status_code=404, detail="Video file does not exist")
        
        # Nombre de descarga seguro: el título viene del topic que escribe el usuario
        safe_title = re.sub(r'[^A-Za-z0-9 _-]', '', video['title']).strip() or 'video'
        safe_title = safe_title.replace(' ', '_')[:80]

        return FileResponse(
            path=str(video_path),
            media_type="video/mp4",
            filename=f"{safe_title}.mp4"
        )
        
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to download video")
        raise HTTPException(status_code=500, detail="No se pudo descargar el vídeo.") from None


@api_router.get("/voices")
async def list_voices(lang: str = "es"):
    """Voces disponibles en Edge TTS para un idioma (p. ej. /api/voices?lang=en)."""
    if not voice.AVAILABLE:
        return {"enabled": False, "voices": [], "current": voice.TTS_VOICE,
                "hint": "Instala edge-tts (pip install edge-tts) para tener voz."}
    try:
        return {
            "enabled": True,
            "current": voice.TTS_VOICE,
            "voices": await voice.list_voices(lang),
        }
    except Exception:
        logger.exception("No se pudo listar las voces")
        raise HTTPException(status_code=502, detail="No se pudo consultar Edge TTS.") from None


# ==================== Health ====================

@api_router.get("/health")
async def health():
    """Comprueba el estado real del servicio (BD incluida).

    El ping va con su propio timeout (2 s) en vez de heredar los 5 s del cliente:
    un healthcheck lento hace que Docker/K8s maten el contenedor por timeout en
    lugar de por el estado real.
    """
    mongo_ok = True
    try:
        await asyncio.wait_for(client.admin.command('ping'), timeout=2)
    except Exception as e:  # también asyncio.TimeoutError (es subclase desde 3.11)
        mongo_ok = False
        logger.warning(f"Healthcheck: MongoDB no responde ({type(e).__name__})")

    payload = {
        "status": "ok" if mongo_ok else "degraded",
        "version": app.version,
        "mongo": "up" if mongo_ok else "down",
        "providers": providers.describe(),
        "videos_dir": str(VIDEOS_DIR),
        "font_configured": bool(FONT_PATH),
        "voice": voice.describe(),
    }
    return JSONResponse(status_code=200 if mongo_ok else 503, content=payload)


# Include the router in the main app
app.include_router(api_router)

# CORS: `allow_credentials=True` junto con `allow_origins=["*"]` no es válido
# (los navegadores lo rechazan) y además abre la API a cualquier web.
# Sin la variable CORS_ORIGINS se sirve sin CORS, que es lo seguro por defecto.
_allowed_origins = [o.strip() for o in os.environ.get('CORS_ORIGINS', '').split(',') if o.strip()]
if _allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
else:
    logger.info("CORS desactivado (define CORS_ORIGINS para permitir un frontend externo)")
