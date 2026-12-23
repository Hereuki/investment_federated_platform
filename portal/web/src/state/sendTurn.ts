// Sends a question: POST /api/v1/turns, keeps the question in memory, opens /c/<id>.
// On an error the caller stays on its screen and shows the refusal panel (web.md 5.3).
// A changing request is never repeated automatically.

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { useNavigate } from "react-router";
import type { TurnRequest } from "../api/generated/model";
import { ApiError } from "../api/http";
import { createTurn } from "../api/portal";
import { useMemory } from "./memory";
import { CONTEXTS_KEY } from "./queries";

export function asApiError(e: unknown): ApiError {
  return e instanceof ApiError ? e : new ApiError(0, "internal_error", "Something went wrong in the page.", null);
}

export function useSendTurn() {
  const { rememberQuestion } = useMemory();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [error, setError] = useState<ApiError | null>(null);
  const [sending, setSending] = useState(false);

  const send = useCallback(
    async (request: TurnRequest): Promise<boolean> => {
      setSending(true);
      setError(null);
      try {
        const created = await createTurn(request);
        rememberQuestion({ request, created });
        navigate(`/c/${encodeURIComponent(created.conversation_id)}`);
        return true;
      } catch (e) {
        const err = asApiError(e);
        if (err.code === "model_route_not_shown") {
          // The route changed since the screen was loaded: read the contexts again so the
          // line above Send shows the route the platform would use now.
          void queryClient.invalidateQueries({ queryKey: CONTEXTS_KEY });
        }
        setError(err);
        return false;
      } finally {
        setSending(false);
      }
    },
    [navigate, queryClient, rememberQuestion],
  );

  return { send, error, sending, clearError: () => setError(null) };
}
