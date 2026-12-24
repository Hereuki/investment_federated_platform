// Testing Library's render, inside the portal's theme (Mantine needs its provider). Component
// tests import `render` from here; the whole application is rendered with renderApp (fakes.tsx).

import { render as rtlRender, type RenderOptions } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { PortalTheme } from "../theme/PortalTheme";

export function render(ui: ReactElement, options: Omit<RenderOptions, "wrapper"> & { scheme?: "light" | "dark" } = {}) {
  const { scheme = "light", ...rest } = options;
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <PortalTheme scheme={scheme} test>
      {children}
    </PortalTheme>
  );
  return rtlRender(ui, { wrapper: Wrapper, ...rest });
}
