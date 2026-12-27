// Answer: a conversation (web.md 5.4). The header shows the conversation's title, context
// band, agent and time pair. Each turn is drawn in order; the newest is open, older ones are
// folded to one line (a turn named by `?turn=`, from the Library, is open too). Under the
// turns: the follow-up box (FollowUp.tsx), disabled while a turn runs, and the link to ask in
// another context or for another date.
// Branch 38: a narrower column in the approved look; older turns are one line each.

import { Anchor, Text, Title, UnstyledButton } from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import type { Context, Me, TurnPointer } from "../api/generated/model";
import { getConversation } from "../api/portal";
import { RUNNING_STATUSES, statusWords, TurnView } from "../answer/TurnView";
import { ContextBand } from "../components/Frame";
import { RefusalPanel } from "../components/RefusalPanel";
import { Waiting } from "../components/Waiting";
import { useLang, useT } from "../i18n";
import { timeInWords } from "../lib/timeChoice";
import { useContexts } from "../state/queries";
import { asApiError } from "../state/sendTurn";
import { FollowUp } from "./FollowUp";

function FoldedTurn({
  pointer,
  open: openAtStart,
  context,
}: {
  pointer: TurnPointer;
  open: boolean;
  context: Context | null;
}) {
  const t = useT();
  const { lang } = useLang();
  const [open, setOpen] = useState(openAtStart);
  if (open) return <TurnView turnId={pointer.turn_id} pointerStatus={pointer.status} context={context} />;
  return (
    <UnstyledButton className="folded" aria-expanded={false} onClick={() => setOpen(true)}>
      {t.screens.conversation.folded(pointer.seq, statusWords(pointer.status, lang))}
    </UnstyledButton>
  );
}

export function Conversation({ me }: { me: Me }) {
  const t = useT();
  const { lang } = useLang();
  const { conversationId = "" } = useParams();
  const [search] = useSearchParams();
  const openTurn = search.get("turn");
  const contexts = useContexts();
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["conversation", conversationId],
    queryFn: () => getConversation(conversationId),
    gcTime: 0,
    staleTime: Number.POSITIVE_INFINITY,
  });
  // A running turn reached `done`: the portal has updated its pointer; read the index again
  // so that the follow-up box opens.
  const [finished, setFinished] = useState<ReadonlySet<string>>(new Set());
  const onFinished = useCallback(
    (turnId: string) => {
      setFinished((before) => new Set([...before, turnId]));
      void queryClient.invalidateQueries({ queryKey: ["conversation", conversationId] });
    },
    [queryClient, conversationId],
  );

  if (query.isPending) return <Waiting text={t.screens.conversation.opening} />;
  if (query.isError) {
    const err = asApiError(query.error);
    return <RefusalPanel code={err.code} message={err.message} auditRef={err.auditRef} />;
  }

  const conversation = query.data;
  const context = contexts.data?.items.find((c) => c.context_id === conversation.context_id) ?? null;
  const turns = [...conversation.turns].sort((a, b) => a.seq - b.seq);
  const newest = turns.at(-1);
  const running = newest !== undefined && RUNNING_STATUSES.has(newest.status) && !finished.has(newest.turn_id);

  return (
    <section className="conversation">
      <header className="conversation-header">
        <p className="crumbs">
          <Anchor component={Link} to="/ask" size="sm">
            {t.screens.conversation.crumbAsk}
          </Anchor>
          <span aria-hidden="true"> / </span>
          <span>{t.screens.conversation.crumb}</span>
        </p>
        <Title order={1} className="conversation-title">
          {conversation.title}
        </Title>
        <div className="conversation-meta">
          {context ? <ContextBand me={me} context={context} /> : <p>{t.screens.conversation.context(conversation.context_id)}</p>}
          <p className="conversation-time">{timeInWords(conversation.time, lang)}</p>
        </div>
      </header>
      {turns.map((pointer) =>
        pointer === newest ? (
          <TurnView
            key={pointer.turn_id}
            turnId={pointer.turn_id}
            pointerStatus={pointer.status}
            context={context}
            onFinished={() => onFinished(pointer.turn_id)}
          />
        ) : (
          <FoldedTurn key={pointer.turn_id} pointer={pointer} open={pointer.turn_id === openTurn} context={context} />
        ),
      )}
      {turns.length === 0 && (
        <Text c="dimmed" className="empty-note">
          {t.screens.conversation.noQuestion}
        </Text>
      )}
      <FollowUp me={me} conversation={conversation} context={context} running={running} />
      <p className="conversation-elsewhere">
        <Anchor component={Link} to="/ask" size="sm">
          {t.screens.conversation.elsewhere}
        </Anchor>
      </p>
    </section>
  );
}
