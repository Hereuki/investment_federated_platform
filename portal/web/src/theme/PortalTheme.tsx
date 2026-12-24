// Mantine around the whole application (main.tsx) and around every component test
// (src/test/render.tsx). The colour scheme follows the system ("auto") until the person switches
// it in the frame; tests start in light, or in the scheme they ask for.

import { MantineProvider } from "@mantine/core";
import { useState, type ReactNode } from "react";
import { cssVariablesResolver, memoryColorSchemeManager, theme } from "./theme";

export function PortalTheme({
  children,
  scheme = "auto",
  test = false,
}: {
  children: ReactNode;
  scheme?: "auto" | "light" | "dark";
  /**
   * Mantine's test mode: no transitions, no portals, and no style elements in the page (jsdom
   * applies no style; a test that reads a screen's text must not read the theme's variables).
   */
  test?: boolean;
}) {
  const [manager] = useState(memoryColorSchemeManager);
  return (
    <MantineProvider
      theme={theme}
      cssVariablesResolver={cssVariablesResolver}
      colorSchemeManager={manager}
      defaultColorScheme={scheme}
      env={test ? "test" : "default"}
      withCssVariables={!test}
      withGlobalClasses={!test}
    >
      {children}
    </MantineProvider>
  );
}
