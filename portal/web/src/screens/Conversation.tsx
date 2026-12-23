// Answer: a conversation (web.md 5.4). The header shows the conversation's title, context
// band, agent and time pair. Each turn is drawn in order; the newest is open, older ones are
// folded to one line. Follow-up questions arrive with branch 32; this build offers a new
// question instead.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import type { Me, TurnPointer } from "../api/generated/model";
import { getConversation } from "../api/portal";
import { statusWords, TurnView } from "../answer/TurnView";
import { ContextBand } from "../components/Frame";
import { RefusalPanel } from "../components/RefusalPanel";
import { timeInWords } from "../lib/timeChoice";
import { useContexts } from "../state/queries";
import { asApiError } from "../state/sendTurn";

function FoldedTurn({ pointer }: { pointer: TurnPointer }) {
  const [open, setOpen] = useState(false);
  if (open) return <TurnView turnId={pointer.turn_id} pointerStatus={pointer.status} />;
  return (
    <button type="button" className="folded" aria-expanded={false} onClick={() => setOpen(true)}>
      Question {pointer.seq} - {statusWords(pointer.status)}
    </button>
  );
}

export function Conversation({ me }: { me: Me }) {
  const { conversationId = "" } = useParams();
  const contexts = useContexts();
  const query = useQuery({
    queryKey: ["conversation", conversationId],
    queryFn: () => getConversation(conversationId),
    gcTime: 0,
    staleTime: Number.POSITIVE_INFINITY,
  });

  if (query.isPending) return <p>Opening the conversation...</p>;
  if (query.isError) {
    const err = asApiError(query.error);
    return <RefusalPanel code={err.code} message={err.message} auditRef={err.auditRef} />;
  }

  const conversation = query.data;
  const context = contexts.data?.items.find((c) => c.context_id === conversation.context_id) ?? null;
  const turns = [...conversation.turns].sort((a, b) => a.seq - b.seq);
  const newest = turns.at(-1);

  return (
    <section className="conversation">
      <header className="conversation-header">
        <h1>{conversation.title}</h1>
        {context ? <ContextBand me={me} context={context} /> : <p>Context {conversation.context_id}</p>}
        <p>{timeInWords(conversation.time)}</p>
      </header>
      {turns.map((pointer) =>
        pointer === newest ? (
          <TurnView key={pointer.turn_id} turnId={pointer.turn_id} pointerStatus={pointer.status} />
        ) : (
          <FoldedTurn key={pointer.turn_id} pointer={pointer} />
        ),
      )}
      {turns.length === 0 && <p>This conversation has no question yet.</p>}
      <p>
        <Link to="/ask">Ask in another context or for another date</Link>
      </p>
    </section>
  );
}
