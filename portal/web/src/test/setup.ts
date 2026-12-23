import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { setCsrfSettings, setUnauthenticatedHandler } from "../api/http";
import { setEventSourceFactory } from "../api/turnStream";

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
});
