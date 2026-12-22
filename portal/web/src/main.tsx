import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { cellFromPort } from "./cell";
import "./styles.css";

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <App cell={cellFromPort(window.location.port)} />
    </StrictMode>,
  );
}
