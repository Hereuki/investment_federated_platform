// The data the screens read, through TanStack Query: in memory only (web.md 4.1).
// me: 60 s. Contexts: 30 s, and read again whenever the Ask screen opens. A turn's content
// is never kept after its screen closes (gcTime 0).

import { useQuery, type QueryClient } from "@tanstack/react-query";
import type { Context, Me } from "../api/generated/model";
import { setCsrfSettings } from "../api/http";
import { getMe, listContexts, listSuggestions } from "../api/portal";
import { useMemory } from "./memory";

export const ME_KEY = ["me"] as const;
export const CONTEXTS_KEY = ["contexts"] as const;

export async function loadMe(): Promise<Me> {
  const me = await getMe();
  setCsrfSettings(me.csrf);
  return me;
}

function signedOut(me: Me): Me {
  return { ...me, signed_in: false, user: null, session: null, areas: { steward: false, oversight: false } };
}

/**
 * The session has ended (sign-out, or 401 on any call): drop every loaded answer, list and
 * context at once, mark `me` as signed out until it is read again, and read it again.
 */
export function dropSession(queryClient: QueryClient): void {
  const me = queryClient.getQueryData<Me>(ME_KEY);
  queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
  if (me) queryClient.setQueryData(ME_KEY, signedOut(me));
  void queryClient.invalidateQueries({ queryKey: ME_KEY });
}

export function useMe() {
  return useQuery({ queryKey: ME_KEY, queryFn: loadMe, staleTime: 60_000 });
}

export function useContexts(options: { refetchOnMount?: boolean | "always" } = {}) {
  return useQuery({
    queryKey: CONTEXTS_KEY,
    queryFn: listContexts,
    staleTime: 30_000,
    refetchOnMount: options.refetchOnMount ?? true,
  });
}

export function useSuggestions(contextId: string | null) {
  return useQuery({
    queryKey: ["suggestions", contextId],
    queryFn: () => listSuggestions(contextId ?? ""),
    enabled: contextId !== null,
    staleTime: 30_000,
  });
}

/**
 * The working context in use: the one chosen in this tab; after a reload the item with
 * `last_used: true`; otherwise none (web.md 4.3).
 */
export function useChosenContext(): { context: Context | null; loading: boolean; contexts: Context[] } {
  const { chosenContextId } = useMemory();
  const contexts = useContexts();
  const items = contexts.data?.items ?? [];
  const id = chosenContextId ?? items.find((c) => c.last_used)?.context_id ?? null;
  return {
    context: items.find((c) => c.context_id === id) ?? null,
    loading: contexts.isPending,
    contexts: items,
  };
}
