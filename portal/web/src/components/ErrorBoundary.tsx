// A script error: "Something went wrong on this screen" with "Reload" (web.md, section 10).
// Nothing typed is sent anywhere.

// The error is kept in the page only; nothing is reported to any address.
import { Button, Paper, Stack, Text } from "@mantine/core";
import { Component, type ReactNode } from "react";
import { useT } from "../i18n";

interface State {
  failed: boolean;
}

/** The notice itself: a function component, so that it can read the language. */
function Failed() {
  const t = useT();
  return (
    <Paper withBorder radius="lg" p="xl" className="full-page" role="alert">
      <Stack gap="md" align="flex-start">
        <Text component="p" fw={600} m={0}>
          {t.screens.errorBoundary.text}
        </Text>
        <Button onClick={() => window.location.reload()}>{t.screens.errorBoundary.reload}</Button>
      </Stack>
    </Paper>
  );
}

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return <Failed />;
  }
}
