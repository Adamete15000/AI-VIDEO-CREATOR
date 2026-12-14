import { useState, useEffect } from "react";
import "@/App.css";
import { BrowserRouter, HashRouter, Routes, Route, Link, useNavigate } from "react-router-dom";
import axios from "axios";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, CardFooter } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { toast } from "sonner";
import { Sparkles, Video, Lightbulb, Download, Clock, CheckCircle2, XCircle, Loader2, Info } from "lucide-react";
import { isDemo, demoVideoSrc } from "@/lib/demoApi";

// En la demo estática (GitHub Pages) no hay servidor que resuelva rutas, así que
// se usa HashRouter; con backend se mantiene BrowserRouter.
const Router = isDemo ? HashRouter : BrowserRouter;
const urlDelVideo = (id) => (isDemo ? demoVideoSrc() : `${API}/videos/${id}/download`);

// Si no hay REACT_APP_BACKEND_URL, se usa ruta relativa /api (funciona detrás
// de un proxy inverso). Antes generaba literalmente "undefined/api/videos".
const BACKEND_URL = (process.env.REACT_APP_BACKEND_URL || "").replace(/\/$/, "");
const API = `${BACKEND_URL}/api`;

// Extrae el mensaje de error que devuelve FastAPI ({"detail": "..."})
const errorMessage = (error, fallback) =>
  error?.response?.data?.detail || error?.message || fallback;

const Dashboard = () => {
  const navigate = useNavigate();
  const [recentVideos, setRecentVideos] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchRecentVideos();
  }, []);

  const fetchRecentVideos = async () => {
    try {
      const response = await axios.get(`${API}/videos`);
      setRecentVideos(response.data.slice(0, 3));
    } catch (error) {
      console.error("Failed to fetch videos", error);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-8" data-testid="dashboard">
      <div className="text-center space-y-4">
        <h1 className="text-5xl sm:text-6xl lg:text-7xl font-bold bg-gradient-to-r from-teal-400 to-cyan-500 bg-clip-text text-transparent">
          Video Automation Studio
        </h1>
        <p className="text-lg text-gray-400 max-w-2xl mx-auto">
          Create professional videos for Instagram, TikTok, and YouTube with AI
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <Card className="bg-zinc-900/50 border-zinc-800 hover:border-teal-500/50 transition-all cursor-pointer" onClick={() => navigate('/create')} data-testid="create-video-card">
          <CardHeader>
            <Video className="w-12 h-12 text-teal-400 mb-2" />
            <CardTitle className="text-white">Create Video</CardTitle>
            <CardDescription>Generate AI-powered videos</CardDescription>
          </CardHeader>
        </Card>

        <Card className="bg-zinc-900/50 border-zinc-800 hover:border-cyan-500/50 transition-all cursor-pointer" onClick={() => navigate('/ideas')} data-testid="generate-ideas-card">
          <CardHeader>
            <Lightbulb className="w-12 h-12 text-cyan-400 mb-2" />
            <CardTitle className="text-white">Generate Ideas</CardTitle>
            <CardDescription>Get AI content suggestions</CardDescription>
          </CardHeader>
        </Card>

        <Card className="bg-zinc-900/50 border-zinc-800 hover:border-purple-500/50 transition-all cursor-pointer" onClick={() => navigate('/library')} data-testid="video-library-card">
          <CardHeader>
            <Sparkles className="w-12 h-12 text-purple-400 mb-2" />
            <CardTitle className="text-white">Video Library</CardTitle>
            <CardDescription>Browse your videos</CardDescription>
          </CardHeader>
        </Card>
      </div>

      {!loading && recentVideos.length > 0 && (
        <div className="space-y-4">
          <h2 className="text-2xl font-semibold text-white">Recent Videos</h2>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {recentVideos.map((video) => (
              <VideoCard key={video.id} video={video} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

const IdeaGenerator = () => {
  const [topic, setTopic] = useState("");
  const [platform, setPlatform] = useState("general");
  const [ideas, setIdeas] = useState([]);
  const [loading, setLoading] = useState(false);

  const generateIdeas = async () => {
    if (!topic.trim()) {
      toast.error("Please enter a topic");
      return;
    }

    setLoading(true);
    try {
      const response = await axios.post(`${API}/ideas/generate`, {
        topic,
        platform
      });
      setIdeas(response.data.ideas);
      toast.success("Ideas generated successfully!");
    } catch (error) {
      console.error("Failed to generate ideas", error);
      toast.error(errorMessage(error, "Failed to generate ideas"));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-6" data-testid="idea-generator">
      <div className="text-center space-y-2">
        <h1 className="text-4xl sm:text-5xl font-bold text-white">AI Idea Generator</h1>
        <p className="text-gray-400">Get creative video content ideas powered by AI</p>
      </div>

      <Card className="bg-zinc-900/50 border-zinc-800">
        <CardHeader>
          <CardTitle className="text-white">Generate Content Ideas</CardTitle>
          <CardDescription>Tell us what you want to create videos about</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="topic" className="text-white">Topic</Label>
            <Input
              id="topic"
              data-testid="idea-topic-input"
              placeholder="e.g., Healthy cooking, Tech reviews, Travel tips"
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              className="bg-zinc-800 border-zinc-700 text-white"
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="platform" className="text-white">Platform (Optional)</Label>
            <Select value={platform} onValueChange={setPlatform}>
              <SelectTrigger className="bg-zinc-800 border-zinc-700 text-white" data-testid="idea-platform-select">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="bg-zinc-800 border-zinc-700">
                <SelectItem value="general">General</SelectItem>
                <SelectItem value="instagram">Instagram</SelectItem>
                <SelectItem value="tiktok">TikTok</SelectItem>
                <SelectItem value="youtube">YouTube</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <Button
            onClick={generateIdeas}
            disabled={loading}
            className="w-full bg-gradient-to-r from-teal-500 to-cyan-500 hover:from-teal-600 hover:to-cyan-600"
            data-testid="generate-ideas-button"
          >
            {loading ? (
              <>
                <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                Generating Ideas...
              </>
            ) : (
              <>
                <Sparkles className="w-4 h-4 mr-2" />
                Generate Ideas
              </>
            )}
          </Button>
        </CardContent>
      </Card>

      {ideas.length > 0 && (
        <Card className="bg-zinc-900/50 border-zinc-800">
          <CardHeader>
            <CardTitle className="text-white">Generated Ideas</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="space-y-3" data-testid="ideas-list">
              {ideas.map((idea, index) => (
                <div key={index} className="p-4 bg-zinc-800/50 rounded-lg border border-zinc-700">
                  <p className="text-white">{idea}</p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
};

const VideoCreator = () => {
  const navigate = useNavigate();
  const [topic, setTopic] = useState("");
  const [platform, setPlatform] = useState("instagram");
  const [aspectRatio, setAspectRatio] = useState("auto");
  const [loading, setLoading] = useState(false);

  const createVideo = async () => {
    if (!topic.trim()) {
      toast.error("Please enter a topic");
      return;
    }

    setLoading(true);
    try {
      const response = await axios.post(`${API}/videos/create`, {
        topic,
        platform,
        aspect_ratio: aspectRatio
      });
      toast.success("Video generation started! Check the library.");
      setTimeout(() => {
        navigate('/library');
      }, 1500);
    } catch (error) {
      console.error("Failed to create video", error);
      toast.error(errorMessage(error, "Failed to create video"));
      setLoading(false);
    }
  };

  return (
    <div className="max-w-2xl mx-auto space-y-6" data-testid="video-creator">
      <div className="text-center space-y-2">
        <h1 className="text-4xl sm:text-5xl font-bold text-white">Create New Video</h1>
        <p className="text-gray-400">AI will generate script, images, and video</p>
      </div>

      <Card className="bg-zinc-900/50 border-zinc-800">
        <CardHeader>
          <CardTitle className="text-white">Video Details</CardTitle>
          <CardDescription>Tell us what video you want to create</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="video-topic" className="text-white">Video Topic</Label>
            <Input
              id="video-topic"
              data-testid="video-topic-input"
              placeholder="e.g., 10 productivity tips for students"
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              className="bg-zinc-800 border-zinc-700 text-white"
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="video-platform" className="text-white">Platform</Label>
            <Select value={platform} onValueChange={setPlatform}>
              <SelectTrigger className="bg-zinc-800 border-zinc-700 text-white" data-testid="video-platform-select">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="bg-zinc-800 border-zinc-700">
                <SelectItem value="instagram">Instagram (Reels)</SelectItem>
                <SelectItem value="tiktok">TikTok</SelectItem>
                <SelectItem value="youtube">YouTube (Shorts)</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-2">
            <Label htmlFor="aspect-ratio" className="text-white">Aspect Ratio</Label>
            <Select value={aspectRatio} onValueChange={setAspectRatio}>
              <SelectTrigger className="bg-zinc-800 border-zinc-700 text-white" data-testid="aspect-ratio-select">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="bg-zinc-800 border-zinc-700">
                <SelectItem value="auto">Auto (based on platform)</SelectItem>
                <SelectItem value="9:16">9:16 (Vertical)</SelectItem>
                <SelectItem value="16:9">16:9 (Horizontal)</SelectItem>
                <SelectItem value="1:1">1:1 (Square)</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <Button
            onClick={createVideo}
            disabled={loading}
            className="w-full bg-gradient-to-r from-purple-500 to-pink-500 hover:from-purple-600 hover:to-pink-600"
            data-testid="create-video-button"
          >
            {loading ? (
              <>
                <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                Creating Video...
              </>
            ) : (
              <>
                <Video className="w-4 h-4 mr-2" />
                Create Video
              </>
            )}
          </Button>
        </CardContent>
      </Card>

      <div className="bg-zinc-900/30 border border-zinc-800 rounded-lg p-4">
        <p className="text-sm text-gray-400">
          <strong className="text-white">Note:</strong> Video generation takes 1-2 minutes. You'll be redirected to the library where you can track progress.
        </p>
      </div>
    </div>
  );
};

const VideoLibrary = () => {
  const [videos, setVideos] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchVideos();
    const interval = setInterval(fetchVideos, 5000); // Poll every 5 seconds
    return () => clearInterval(interval);
  }, []);

  const fetchVideos = async () => {
    try {
      const response = await axios.get(`${API}/videos`);
      setVideos(response.data);
    } catch (error) {
      console.error("Failed to fetch videos", error);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6" data-testid="video-library">
      <div className="text-center space-y-2">
        <h1 className="text-4xl sm:text-5xl font-bold text-white">Video Library</h1>
        <p className="text-gray-400">All your generated videos</p>
      </div>

      {loading ? (
        <div className="text-center py-12">
          <Loader2 className="w-12 h-12 animate-spin mx-auto text-teal-400" />
        </div>
      ) : videos.length === 0 ? (
        <Card className="bg-zinc-900/50 border-zinc-800">
          <CardContent className="py-12 text-center">
            <Video className="w-16 h-16 mx-auto mb-4 text-gray-600" />
            <p className="text-gray-400">No videos yet. Create your first video!</p>
          </CardContent>
        </Card>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {videos.map((video) => (
            <VideoCard key={video.id} video={video} showDetails />
          ))}
        </div>
      )}
    </div>
  );
};

const VideoCard = ({ video, showDetails = false }) => {
  const statusConfig = {
    queued: { icon: Clock, color: "text-yellow-400", bg: "bg-yellow-400/10", label: "Queued" },
    generating: { icon: Loader2, color: "text-blue-400", bg: "bg-blue-400/10", label: "Generating" },
    completed: { icon: CheckCircle2, color: "text-green-400", bg: "bg-green-400/10", label: "Completed" },
    failed: { icon: XCircle, color: "text-red-400", bg: "bg-red-400/10", label: "Failed" }
  };

  const config = statusConfig[video.status] || statusConfig.queued;

  // Tiempo transcurrido desde que se encoló: el usuario ve que algo avanza
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (video.status !== 'generating') return undefined;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [video.status]);
  const elapsed = video.status === 'generating' && video.created_at
    ? Math.max(0, Math.round((now - new Date(video.created_at).getTime()) / 1000))
    : null;
  const StatusIcon = config.icon;

  const handleDownload = async () => {
    try {
      const response = await axios.get(`${API}/videos/${video.id}/download`, {
        responseType: 'blob'
      });
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `${video.title}.mp4`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      toast.success("Download started!");
    } catch (error) {
      console.error("Download failed", error);
      toast.error(errorMessage(error, "Download failed"));
    }
  };

  return (
    <Card className="bg-zinc-900/50 border-zinc-800 hover:border-zinc-700 transition-all" data-testid={`video-card-${video.id}`}>
      <CardHeader>
        <div className="flex items-start justify-between">
          <div className="flex-1">
            <CardTitle className="text-white text-lg">{video.title}</CardTitle>
            {isDemo && video.status === 'completed' && (
              <Badge variant="outline" className="mt-2 border-amber-500/40 text-amber-300 text-xs">
                Pre-rendered example
              </Badge>
            )}
            <CardDescription className="mt-1">{video.topic}</CardDescription>
          </div>
          <Badge className={`${config.bg} ${config.color} border-0`}>
            <StatusIcon className={`w-3 h-3 mr-1 ${video.status === 'generating' ? 'animate-spin' : ''}`} />
            {config.label}
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="space-y-2">
        <div className="flex gap-2">
          <Badge variant="outline" className="border-zinc-700 text-gray-400">
            {video.platform}
          </Badge>
          <Badge variant="outline" className="border-zinc-700 text-gray-400">
            {video.aspect_ratio}
          </Badge>
        </div>
        {video.status === 'completed' && (
          <video
            src={urlDelVideo(video.id)}
            controls
            loop
            playsInline
            preload="metadata"
            data-testid={`preview-${video.id}`}
            className="mx-auto max-h-72 w-auto rounded-lg border border-zinc-800 bg-black"
          />
        )}
        {video.status === 'generating' && (
          <div className="space-y-1">
            {/* Barra indeterminada: no sabemos el % real, así que no lo inventamos */}
            <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800">
              <div className="h-full w-1/3 animate-pulse rounded-full bg-gradient-to-r from-teal-500 to-cyan-500" />
            </div>
            <p className="text-xs text-gray-500">
              Generating video… {elapsed !== null && `(${elapsed}s)`}
            </p>
          </div>
        )}
      </CardContent>
      {video.status === 'completed' && (
        <CardFooter>
          <Button
            onClick={handleDownload}
            className="w-full bg-teal-500 hover:bg-teal-600"
            data-testid={`download-button-${video.id}`}
          >
            <Download className="w-4 h-4 mr-2" />
            Download
          </Button>
        </CardFooter>
      )}
      {video.status === 'failed' && video.error && (
        <CardFooter>
          <p className="text-xs text-red-400">{video.error}</p>
        </CardFooter>
      )}
    </Card>
  );
};

/**
 * Aviso de modo demo.
 *
 * La web de GitHub Pages no tiene backend: el "servidor" es un simulador en el
 * navegador y todos los vídeos que se crean apuntan al mismo mp4 de ejemplo.
 * Sin este cartel parece que la app está rota o que "siempre sale el mismo
 * vídeo" es un fallo; con él queda claro qué es la demo y dónde está lo real.
 */
const DemoBanner = () => (
  <div className="bg-amber-500/10 border-b border-amber-500/30" data-testid="demo-banner">
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-3 flex flex-col sm:flex-row sm:items-center gap-2 sm:gap-4">
      <span className="inline-flex items-center gap-2 text-amber-300 text-sm font-semibold whitespace-nowrap">
        <Info className="w-4 h-4" />
        Demo mode
      </span>
      <p className="text-sm text-amber-100/80 flex-1">
        This is a static build on GitHub Pages: the backend is simulated in your
        browser, so every video you create is the same pre-rendered example (voice
        + burned-in subtitles). Run the backend locally to generate real ones.
      </p>
      <a
        href="https://github.com/adamete15000/AI-VIDEO-CREATOR#quick-start"
        target="_blank"
        rel="noreferrer"
        className="text-sm font-medium text-amber-300 underline decoration-amber-500/40 hover:text-amber-200 whitespace-nowrap"
      >
        How to run it →
      </a>
    </div>
  </div>
);

const Navigation = () => {
  return (
    <nav className="border-b border-zinc-800 mb-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-16">
          <Link to="/" className="flex items-center space-x-2">
            <Video className="w-8 h-8 text-teal-400" />
            <span className="text-xl font-bold text-white">VideoAI</span>
          </Link>
          <div className="flex space-x-4">
            <Link to="/">
              <Button variant="ghost" className="text-gray-400 hover:text-white" data-testid="nav-dashboard">
                Dashboard
              </Button>
            </Link>
            <Link to="/create">
              <Button variant="ghost" className="text-gray-400 hover:text-white" data-testid="nav-create">
                Create
              </Button>
            </Link>
            <Link to="/ideas">
              <Button variant="ghost" className="text-gray-400 hover:text-white" data-testid="nav-ideas">
                Ideas
              </Button>
            </Link>
            <Link to="/library">
              <Button variant="ghost" className="text-gray-400 hover:text-white" data-testid="nav-library">
                Library
              </Button>
            </Link>
          </div>
        </div>
      </div>
    </nav>
  );
};

function App() {
  return (
    <div className="App">
      <Router>
        <Navigation />
        {isDemo && <DemoBanner />}
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/create" element={<VideoCreator />} />
            <Route path="/ideas" element={<IdeaGenerator />} />
            <Route path="/library" element={<VideoLibrary />} />
          </Routes>
        </div>
      </Router>
    </div>
  );
}

export default App;