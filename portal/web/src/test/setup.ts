import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { setCsrfSettings, setUnauthenticatedHandler } from "../api/http";
import { setEventSourceFactory } from "../api/turnStream";

// findBy... and waitFor wait up to 5 s, not 1 s: the first test of a file renders the whole
// application cold, and a loaded build machine took 1.5 s for it (branch 36, history.test.tsx).
configure({ asyncUtilTimeout: 5_000 });

// What Mantine asks of a browser and jsdom lacks (branch 38): media queries (the colour scheme
// "auto" and the narrow-screen menu) and the size observer. Light, wide screen.
if (!window.matchMedia) {
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    }),
  });
}
class SizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in window)) {
  Object.defineProperty(window, "ResizeObserver", { configurable: true, writable: true, value: SizeObserver });
}
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {};
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  setEventSourceFactory(null);
  setUnauthenticatedHandler(null);
  setCsrfSettings({ cookie: "", header: "X-CSRFToken" });
  for (const part of document.cookie.split(";")) {
    const name = part.split("=")[0]?.trim();
    if (name) document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  }
  window.history.replaceState(null, "", "/");
  document.documentElement.removeAttribute("data-mantine-color-scheme");
});
