/**
 * Modo demostración: backend simulado en el navegador.
 *
 * Sirve para publicar la interfaz como web estática (GitHub Pages) sin
 * depender de un servidor. Se activa con REACT_APP_DEMO_MODE=true y solo
 * entonces se instala como adaptador de axios; el build normal no lo usa.
 *
 * Los endpoints imitan a los del backend real (mismos campos, mismos estados),
 * así que la interfaz se comporta igual que en producción.
 */
import axios from "axios";

export const isDemo = process.env.REACT_APP_DEMO_MODE === "true";

const PUBLIC = process.env.PUBLIC_URL || ".";

/** URL del mp4 de ejemplo, servido como fichero estático. */
export const demoVideoSrc = () => `${PUBLIC}/demo-video.mp4`;

const espera = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Estado en memoria: se pierde al recargar, que en una demo es lo esperado.
let videos = [];
let contador = 0;

const ahora = () => new Date().toISOString();

/** La generación avanza sola con el tiempo: queued -> generating -> completed. */
function estado(video) {
  const transcurrido = Date.now() - new Date(video.created_at).getTime();
  if (transcurrido < 1200) return { ...video, status: "queued" };
  if (transcurrido < 4200) return { ...video, status: "generating" };
  return {
    ...video,
    status: "completed",
    video_path: "/demo/video.mp4",
    completed_at: new Date(
      new Date(video.created_at).getTime() + 4200
    ).toISOString(),
  };
}

const IDEAS = [
  "3 cosas que cambian tu escritorio y no cuestan nada",
  "El truco de 2 minutos que hace que estudiar cunda",
  "Antes / después de tu rutina en 15 segundos",
  "Lo que NO te cuentan sobre organizarse con Notion",
  "Prueba esto durante 7 días y cuenta qué pasa",
  "El error nº1 al hacer apuntes (y cómo evitarlo)",
  "Reacciona a los 5 mitos más repetidos sobre el tema",
  "Una rutina de lunes a viernes en 5 escenas",
];

const ETIQUETAS = {
  instagram: "Instagram",
  tiktok: "TikTok",
  youtube: "YouTube",
};

function respuesta(data, status = 200, config = {}) {
  return Promise.resolve({
    data,
    status,
    statusText: status === 200 ? "OK" : "ERROR",
    headers: {},
    config,
    request: {},
  });
}

function error(status, detail, config) {
  const err = new Error(detail);
  err.response = { data: { detail }, status, headers: {}, config };
  err.config = config;
  return Promise.reject(err);
}

async function adaptador(config) {
  const url = String(config.url || "").split("?")[0];
  const metodo = String(config.method || "get").toLowerCase();
  const cuerpo = config.data
    ? typeof config.data === "string"
      ? JSON.parse(config.data)
      : config.data
    : {};

  // latencia artificial: hace que los estados de carga se vean de verdad
  await espera(220);

  if (metodo === "get" && url.endsWith("/videos")) {
    const lista = videos
      .map(estado)
      .slice()
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    return respuesta(lista, 200, config);
  }

  if (metodo === "post" && url.endsWith("/videos/create")) {
    if (!cuerpo.topic || !cuerpo.topic.trim()) {
      return error(422, "El tema es obligatorio.", config);
    }
    if (!ETIQUETAS[cuerpo.platform]) {
      return error(422, "Plataforma no soportada.", config);
    }
    contador += 1;
    const video = {
      id: `demo-${contador}`,
      title: `Video about ${cuerpo.topic}`,
      topic: cuerpo.topic,
      platform: cuerpo.platform,
      aspect_ratio: cuerpo.aspect_ratio || "auto",
      status: "queued",
      script: null,
      video_path: null,
      error: null,
      created_at: ahora(),
      completed_at: null,
    };
    videos.push(video);
    return respuesta(video, 200, config);
  }

  if (metodo === "post" && url.endsWith("/ideas/generate")) {
    if (!cuerpo.topic || !cuerpo.topic.trim()) {
      return error(422, "El tema es obligatorio.", config);
    }
    return respuesta(
      {
        id: `ideas-${Date.now()}`,
        topic: cuerpo.topic,
        platform: cuerpo.platform || "general",
        ideas: IDEAS,
        timestamp: ahora(),
      },
      200,
      config
    );
  }

  const descarga = url.match(/\/videos\/([^/]+)\/download$/);
  if (metodo === "get" && descarga) {
    const video = videos.find((v) => v.id === descarga[1]);
    if (!video) return error(404, "Video not found", config);
    const actual = estado(video);
    if (actual.status !== "completed") {
      return error(400, `Video is not ready (status: ${actual.status})`, config);
    }
    const blob = await fetch(demoVideoSrc()).then((r) => r.blob());
    return respuesta(blob, 200, config);
  }

  return error(404, `Sin ruta para ${metodo.toUpperCase()} ${url}`, config);
}

export function installDemoApi() {
  axios.defaults.adapter = adaptador;
  // eslint-disable-next-line no-console
  console.info(
    "[VideoAI] Modo demo: backend simulado en el navegador. " +
      "Para generar vídeos de verdad, levanta el backend y quita REACT_APP_DEMO_MODE."
  );
}
