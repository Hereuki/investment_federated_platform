// The routes (web.md section 5) and the rules that hold for all of them: GET /api/v1/me
// first; every route except /signin and /help needs `me.signed_in`; a 401 on any call drops
// all loaded data and opens /signin?next=<route>.

import { Button, Paper, Stack, Text } from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router";
import type { Me } from "./api/generated/model";
import { setUnauthenticatedHandler } from "./api/http";
import { Frame } from "./components/Frame";
import { Waiting } from "./components/Waiting";
import { Ask } from "./screens/Ask";
import { ContextPicker } from "./screens/ContextPicker";
import { Conversation } from "./screens/Conversation";
import { History } from "./screens/History";
import { Library } from "./screens/Library";
import { Help, NotFound } from "./screens/Placeholders";
import { Oversight } from "./screens/stewardship/Oversight";
import { Steward } from "./screens/stewardship/Steward";
import { SignIn } from "./screens/SignIn";
import { useT } from "./i18n";
import { useMemory } from "./state/memory";
import { dropSession, useChosenContext, useMe } from "./state/queries";

export const PORTAL_UNREACHABLE = "The portal cannot be reached";

/** 401 unauthenticated on any call: forget everything, then the sign-in screen. */
function useUnauthenticatedHandler() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const { forgetAll } = useMemory();
  const route = useRef("/");
  useEffect(() => {
    route.current = `${location.pathname}${location.search}`;
  }, [location.pathname, location.search]);

  useEffect(() => {
    setUnauthenticatedHandler(() => {
      const next = route.current.startsWith("/signin") ? "/" : route.current;
      forgetAll();
      dropSession(queryClient);
      navigate(`/signin?next=${encodeURIComponent(next)}`, { replace: true });
    });
    return () => setUnauthenticatedHandler(null);
  }, [forgetAll, navigate, queryClient]);
}

function RequireSignedIn({ me, children }: { me: Me; children: ReactNode }) {
  const location = useLocation();
  if (!me.signed_in) {
    const next = `${location.pathname}${location.search}`;
    return <Navigate to={`/signin?next=${encodeURIComponent(next)}`} replace />;
  }
  return <>{children}</>;
}

/** "/" has no screen: /ask, or /contexts when no context is chosen. */
function Home() {
  const { context, loading } = useChosenContext();
  const t = useT();
  if (loading) return <Waiting text={t.app.loadingContexts} />;
  return <Navigate to={context ? "/ask" : "/contexts"} replace />;
}

export function App() {
  useUnauthenticatedHandler();
  const me = useMe();
  const t = useT();

  if (me.isPending) {
    return (
      <div className="full-page">
        <Waiting text={t.app.loading} />
      </div>
    );
  }
  if (me.isError) {
    // No screen is drawn from memory.
    return (
      <Paper withBorder radius="lg" p="xl" className="full-page" role="alert">
        <Stack gap="md" align="flex-start">
          <Text component="p" fw={600} m={0}>
            {t.app.unreachable}
          </Text>
          <Button onClick={() => void me.refetch()}>{t.app.tryAgain}</Button>
        </Stack>
      </Paper>
    );
  }

  const m = me.data;
  const guarded = (screen: ReactNode) => <RequireSignedIn me={m}>{screen}</RequireSignedIn>;
  return (
    <Frame me={m}>
      <Routes>
        <Route path="/signin" element={<SignIn me={m} />} />
        <Route path="/help" element={<Help />} />
        <Route path="/" element={guarded(<Home />)} />
        <Route path="/contexts" element={guarded(<ContextPicker me={m} />)} />
        <Route path="/ask" element={guarded(<Ask me={m} />)} />
        <Route path="/c/:conversationId" element={guarded(<Conversation me={m} />)} />
        <Route path="/history" element={guarded(<History />)} />
        <Route path="/library" element={guarded(<Library />)} />
        <Route path="/steward/*" element={guarded(<Steward me={m} />)} />
        <Route path="/oversight/*" element={guarded(<Oversight me={m} />)} />
        <Route path="*" element={guarded(<NotFound />)} />
      </Routes>
    </Frame>
  );
}
