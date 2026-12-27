// Library (web.md 5.6): the pinned answers from GET /api/v1/library/pins: the conversation's
// generated title, the context, the date pinned, "Unpin". Choosing one opens
// /c/<conversation_id> at that turn (only ids in the address, never text). There are no saved
// questions and no shared links in this build (fix B4): they would store typed text or widen
// who can read an answer.
// Branch 38: a list of rows in the new look, each with its agent's icon.

import { Button, Paper, Text, Title } from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "../api/http";
import { listPins, unpinTurn } from "../api/portal";
import { RefusalPanel } from "../components/RefusalPanel";
import { Waiting } from "../components/Waiting";
import { messages, useLang, useT } from "../i18n";
import { formatDate } from "../lib/dates";
import { useContexts } from "../state/queries";
import { asApiError } from "../state/sendTurn";
import { agentLook, agentStyle } from "../theme/agents";
import { AgentIcon } from "../theme/icons";

/** In English; the screen shows them in the language in use (i18n/messages/screens.ts). */
export const LIBRARY_EMPTY = messages("en").screens.library.empty;
export const LIBRARY_NOTE = messages("en").screens.library.note;

export function Library() {
  const t = useT();
  const { lang } = useLang();
  const words = t.screens.library;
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
      <Title order={1} className="page-title">
        {words.title}
      </Title>
      <Text c="dimmed" className="note page-lead">
        {words.note}
      </Text>
      {error && <RefusalPanel code={error.code} message={error.message} auditRef={error.auditRef} />}
      {query.isPending && <Waiting text={words.loading} />}
      {query.isError && (
        <RefusalPanel
          code={asApiError(query.error).code}
          message={asApiError(query.error).message}
          auditRef={asApiError(query.error).auditRef}
          onAction={() => void query.refetch()}
        />
      )}
      {query.data && query.data.items.length === 0 && (
        <Paper withBorder radius="lg" p="lg" className="empty-card">
          <Text c="dimmed">{words.empty}</Text>
        </Paper>
      )}
      {query.data && query.data.items.length > 0 && (
        <ul className="row-list">
          {query.data.items.map((pin) => (
            <li key={pin.turn_id} className="library-item row" style={agentStyle(pin.agent)}>
              <span className="agent-tile agent-tile-small" aria-hidden="true">
                <AgentIcon agent={agentLook(pin.agent).id} size={16} />
              </span>
              <span className="row-main">
                <Link
                  className="row-title"
                  to={`/c/${encodeURIComponent(pin.conversation_id)}?turn=${encodeURIComponent(pin.turn_id)}`}
                >
                  {pin.title}
                </Link>
                <span className="row-meta">
                  <span className="context">{labelOf(pin.context_id)}</span>
                  <span className="when">{words.pinned(formatDate(pin.pinned_at, lang))}</span>
                </span>
              </span>
              <Button variant="default" size="xs" onClick={() => void unpin(pin.turn_id)}>
                {words.unpin}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
