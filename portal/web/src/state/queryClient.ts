import { QueryClient } from "@tanstack/react-query";

// Answers are kept in memory only. Nothing is retried by itself: a refusal is shown at once,
// and a changing request is never repeated without the person asking (web.md 4.1).
export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  });
}
