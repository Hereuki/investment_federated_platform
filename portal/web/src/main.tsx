import "@fontsource/inter/latin-400.css";
import "@fontsource/inter/latin-500.css";
import "@fontsource/inter/latin-600.css";
import "@fontsource/inter/latin-700.css";
import "@mantine/core/styles.css";
import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { App } from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { LangProvider } from "./i18n";
import { MemoryProvider } from "./state/memory";
import { makeQueryClient } from "./state/queryClient";
import "./styles.css";
import { PortalTheme } from "./theme/PortalTheme";

// Inter comes with the page (assets/inter-latin-<weight>-normal.<hash>.woff2): no font, script or
// style is fetched from another address (web.md 4.2).
const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <LangProvider>
      <PortalTheme>
        <ErrorBoundary>
          <QueryClientProvider client={makeQueryClient()}>
            <BrowserRouter>
              <MemoryProvider>
                <App />
              </MemoryProvider>
            </BrowserRouter>
          </QueryClientProvider>
        </ErrorBoundary>
      </PortalTheme>
      </LangProvider>
    </StrictMode>,
  );
}
