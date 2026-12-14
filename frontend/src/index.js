import React from "react";
import ReactDOM from "react-dom/client";
import "@/index.css";
import App from "@/App";
import { installDemoApi } from "@/lib/demoApi";

// Solo en el build de demostración (GitHub Pages): backend simulado en el navegador
if (process.env.REACT_APP_DEMO_MODE === "true") {
  installDemoApi();
}

const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
