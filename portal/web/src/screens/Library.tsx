// Library (web.md 5.6): the pinned answers from GET /api/v1/library/pins: the conversation's
// generated title, the context, the date pinned, "Unpin". Choosing one opens
// /c/<conversation_id> at that turn (only ids in the address, never text). There are no saved
// questions and no shared links in this build (fix B4): they would store typed text or widen
// who can read an answer.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "../api/http";
import { listPins, unpinTurn } from "../api/portal";
import { RefusalPanel } from "../components/RefusalPanel";
import { formatDate } from "../lib/dates";
import { useContexts } from "../state/queries";
import { asApiError } from "../state/sendTurn";

export const LIBRARY_EMPTY = "You have pinned no answer yet. Use \"Pin\" under an answer to keep it here.";
export const LIBRARY_NOTE = "Pins are private. Opening a pinned answer checks your access again.";

export function Library() {
  const queryClient = useQueryClient();
  const contexts = useContexts();
  const [error, setError] = useState<ApiError | null>(null);
  const query = useQuery({ queryKey: ["pins"], queryFn: listPins, staleTime: 0, gcTime: 0 });
  const labelOf = (id: string) => contexts.data?.items.find((c) => c.context_id === id)?.label ?? id;

  const unpin = async (turnId: string) => {
    setError(null);
    try {
      await unpinTurn(turnId);
      await queryClient.invalidateQueries({ queryKey: ["pins"] });
    } catch (e) {
      setError(asApiError(e));
    }
  };

  return (
    <section className="library">
      <h1>Library</h1>
      <p className="note">{LIBRARY_NOTE}</p>
      {error && <RefusalPanel code={error.code} message={error.message} auditRef={error.auditRef} />}
      {query.isPending && <p>Loading your pinned answers...</p>}
      {query.isError && (
        <RefusalPanel
          code={asApiError(query.error).code}
          message={asApiError(query.error).message}
          auditRef={asApiError(query.error).auditRef}
          onAction={() => void query.refetch()}
        />
      )}
      {query.data && query.data.items.length === 0 && <p>{LIBRARY_EMPTY}</p>}
      {query.data && query.data.items.length > 0 && (
        <ul>
          {query.data.items.map((pin) => (
            <li key={pin.turn_id} className="library-item">
              <Link
                to={`/c/${encodeURIComponent(pin.conversation_id)}?turn=${encodeURIComponent(pin.turn_id)}`}
              >
                {pin.title}
              </Link>{" "}
              <span className="context">{labelOf(pin.context_id)}</span>{" "}
              <span className="when">pinned {formatDate(pin.pinned_at)}</span>{" "}
              <button type="button" onClick={() => void unpin(pin.turn_id)}>
                Unpin
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
