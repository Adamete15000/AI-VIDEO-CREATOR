from fastapi import FastAPI, APIRouter, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, StreamingResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional
import uuid
from datetime import datetime, timezone
import asyncio
import io

# Import AI services
from emergentintegrations.llm.chat import LlmChat, UserMessage
from emergentintegrations.llm.gemeni.image_generation import GeminiImageGeneration

# Import video processing
from moviepy.editor import ImageClip, TextClip, CompositeVideoClip, concatenate_videoclips
from PIL import Image, ImageDraw, ImageFont
import numpy as np

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Create the main app without a prefix
app = FastAPI(title="Video Automation API", version="1.0.0")

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Get API key
EMERGENT_LLM_KEY = os.environ.get('EMERGENT_LLM_KEY')

# Create videos directory
VIDEOS_DIR = ROOT_DIR / 'videos'
VIDEOS_DIR.mkdir(exist_ok=True)


# ==================== Models ====================

class IdeaGenerateRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=500)
    platform: str = Field(default="general")  # instagram, tiktok, youtube, general

class IdeaResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    topic: str
    platform: str
    ideas: List[str]
    timestamp: datetime

class VideoCreateRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=500)
    platform: str = Field(..., pattern="^(instagram|tiktok|youtube)$")
    aspect_ratio: str = Field(default="auto")  # 9:16, 16:9, 1:1, auto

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

class VideoGenerationService:
    def __init__(self):
        self.llm_key = EMERGENT_LLM_KEY
        self.image_gen = GeminiImageGeneration(api_key=self.llm_key)
    
    async def generate_script(self, topic: str, platform: str, aspect_ratio: str) -> str:
        """Generate video script using GPT-5"""
        try:
            duration_map = {
                "instagram": "15-30 seconds",
                "tiktok": "15-60 seconds",
                "youtube": "30-60 seconds"
            }
            duration = duration_map.get(platform, "30 seconds")
            
            chat = LlmChat(
                api_key=self.llm_key,
                session_id=f"script_{uuid.uuid4()}",
                system_message=f"You are a professional video script writer for social media. Create engaging, viral-worthy scripts."
            ).with_model("openai", "gpt-5")
            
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
            
            message = UserMessage(text=prompt)
            response = await chat.send_message(message)
            
            logger.info(f"Generated script for topic: {topic}")
            return response
            
        except Exception as e:
            logger.error(f"Script generation failed: {e}")
            raise Exception(f"Failed to generate script: {str(e)}")
    
    async def generate_images(self, script: str, count: int = 5) -> List[bytes]:
        """Generate images using Gemini imagen-3.0"""
        try:
            # Extract scene descriptions from script
            scenes = []
            for line in script.split('\n'):
                if '[Scene' in line or line.strip().startswith('Scene'):
                    scenes.append(line)
            
            # Generate prompts for each scene
            prompts = []
            for i, scene in enumerate(scenes[:count]):
                # Clean scene description
                scene_text = scene.replace(f'[Scene {i+1}]', '').strip()
                prompt = f"Cinematic, high-quality image: {scene_text[:200]}, vibrant colors, professional photography"
                prompts.append(prompt)
            
            # If we don't have enough scenes, create generic prompts
            while len(prompts) < count:
                prompts.append(f"Abstract colorful background, modern design, vibrant, professional")
            
            # Generate images
            images = []
            for prompt in prompts[:count]:
                try:
                    image_bytes_list = await self.image_gen.generate_images(
                        prompt=prompt,
                        model="imagen-3.0-generate-002",
                        number_of_images=1
                    )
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
            raise Exception(f"Failed to generate images: {str(e)}")
    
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
                    aspect_ratio: str, platform: str) -> str:
        """Create video from images and script"""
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
            
            # Create clips from images
            clips = []
            duration_per_clip = 3.0  # 3 seconds per image
            
            for i, img_bytes in enumerate(images):
                # Load image
                img = Image.open(io.BytesIO(img_bytes))
                
                # Resize to fit dimensions while maintaining aspect ratio
                img.thumbnail((width, height), Image.Resampling.LANCZOS)
                
                # Create new image with correct dimensions and paste resized image
                final_img = Image.new('RGB', (width, height), (20, 20, 30))
                offset = ((width - img.width) // 2, (height - img.height) // 2)
                final_img.paste(img, offset)
                
                # Convert to numpy array
                img_array = np.array(final_img)
                
                # Create clip
                clip = ImageClip(img_array).set_duration(duration_per_clip)
                
                # Add text overlay with scene number
                try:
                    txt_clip = TextClip(
                        f"Scene {i+1}",
                        fontsize=50,
                        color='white',
                        font='Arial',
                        stroke_color='black',
                        stroke_width=2
                    ).set_position(('center', 50)).set_duration(duration_per_clip)
                    
                    clip = CompositeVideoClip([clip, txt_clip])
                except Exception as e:
                    logger.warning(f"Failed to add text overlay: {e}")
                
                clips.append(clip)
            
            # Concatenate all clips
            final_video = concatenate_videoclips(clips, method="compose")
            
            # Save video
            video_filename = f"{video_id}.mp4"
            video_path = VIDEOS_DIR / video_filename
            
            final_video.write_videofile(
                str(video_path),
                fps=24,
                codec='libx264',
                audio=False,
                preset='medium',
                threads=4
            )
            
            # Close clips to free memory
            final_video.close()
            for clip in clips:
                clip.close()
            
            logger.info(f"Video created: {video_path}")
            return str(video_path)
            
        except Exception as e:
            logger.error(f"Video creation failed: {e}")
            raise Exception(f"Failed to create video: {str(e)}")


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
        images = await video_service.generate_images(script, count=5)
        
        # Create video (runs in thread pool)
        loop = asyncio.get_event_loop()
        video_path = await loop.run_in_executor(
            None,
            video_service.create_video,
            video_id,
            script,
            images,
            aspect_ratio,
            platform
        )
        
        # Update status to completed
        await db.videos.update_one(
            {"id": video_id},
            {"$set": {
                "status": "completed",
                "video_path": video_path,
                "completed_at": datetime.now(timezone.utc).isoformat()
            }}
        )
        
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
    """Generate content ideas using GPT-5"""
    try:
        chat = LlmChat(
            api_key=EMERGENT_LLM_KEY,
            session_id=f"ideas_{uuid.uuid4()}",
            system_message="You are a creative social media content strategist."
        ).with_model("openai", "gpt-5")
        
        platform_context = ""
        if request.platform != "general":
            platform_context = f" specifically for {request.platform.upper()}"
        
        prompt = f"""Generate 8 creative video content ideas about: {request.topic}{platform_context}

Each idea should be:
- Unique and engaging
- Suitable for short-form video content
- Viral-worthy and attention-grabbing

Format: Return ONLY the ideas as a numbered list (1-8), one idea per line."""
        
        message = UserMessage(text=prompt)
        response = await chat.send_message(message)
        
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
        
    except Exception as e:
        logger.error(f"Idea generation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to generate ideas: {str(e)}")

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
        
    except Exception as e:
        logger.error(f"Video creation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to create video: {str(e)}")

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
        
    except Exception as e:
        logger.error(f"Failed to list videos: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to list videos: {str(e)}")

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
    except Exception as e:
        logger.error(f"Failed to get video: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get video: {str(e)}")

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
        
        return FileResponse(
            path=str(video_path),
            media_type="video/mp4",
            filename=f"{video['title'].replace(' ', '_')}.mp4"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to download video: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to download video: {str(e)}")


# Include the router in the main app
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()