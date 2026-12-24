// History (web.md 5.6): the person's conversations from GET /api/v1/conversations, grouped by
// context, newest first: the generated title, the date of the last turn, the number of turns.
// A filter by context and a switch "Show archived"; "Archive" / "Restore" call PATCH.
// Choosing a conversation opens /c/<id>; its content is fetched then, with the platform's fresh
// check. Titles are generated and content-free (fix B4), so the list shows nothing a person
// typed; it lists even when the platform is down, because it is the portal's own index.
// Branch 38: a list of rows in the new look, each with its agent's icon.

import { Button, Checkbox, NativeSelect, Paper, Text, Title } from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import type { ConversationSummary } from "../api/generated/model";
import { ApiError } from "../api/http";
import { listConversations, setArchived } from "../api/portal";
import { RefusalPanel } from "../components/RefusalPanel";
import { Waiting } from "../components/Waiting";
import { formatDate } from "../lib/dates";
import { useContexts } from "../state/queries";
import { asApiError } from "../state/sendTurn";
import { agentLook, agentStyle } from "../theme/agents";
import { AgentIcon } from "../theme/icons";

export const HISTORY_EMPTY = "You have no conversations here yet.";
export const HISTORY_EMPTY_ARCHIVED = "You have no archived conversations.";
export const HISTORY_NOTE =
  "Titles are made by the platform from the agent, the context and the date. Opening a conversation checks your access again.";

interface Group {
  contextId: string;
  label: string;
  items: ConversationSummary[];
}

function groups(items: ConversationSummary[], labelOf: (id: string) => string): Group[] {
  const byContext = new Map<string, Group>();
  // The list arrives newest first; the groups keep that order (the group of the newest first).
  for (const item of items) {
    const group = byContext.get(item.context_id) ?? { contextId: item.context_id, label: labelOf(item.context_id), items: [] };
    group.items.push(item);
    byContext.set(item.context_id, group);
  }
  return [...byContext.values()];
}

function turnsInWords(n: number): string {
  return n === 1 ? "1 question" : `${n} questions`;
}

export function History() {
  const queryClient = useQueryClient();
  const contexts = useContexts();
  const [archived, setShowArchived] = useState(false);
  const [contextId, setContextId] = useState<string>("");
  const [changeError, setChangeError] = useState<ApiError | null>(null);
  const query = useQuery({
    queryKey: ["conversations", archived, contextId],
    queryFn: () => listConversations(archived, contextId || null),
    staleTime: 0,
    gcTime: 0,
  });

  const labelOf = (id: string) => contexts.data?.items.find((c) => c.context_id === id)?.label ?? id;

  const change = async (conversationId: string, toArchived: boolean) => {
    setChangeError(null);
    try {
      await setArchived(conversationId, toArchived);
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
    } catch (e) {
      setChangeError(asApiError(e));
    }
  };

  const filterIds = new Set<string>([
    ...(contexts.data?.items.map((c) => c.context_id) ?? []),
    ...(query.data?.items.map((c) => c.context_id) ?? []),
  ]);

  return (
    <section className="history">
      <Title order={1} className="page-title">
        History
      </Title>
      <Text c="dimmed" className="note page-lead">
        {HISTORY_NOTE}
      </Text>
      <div className="history-filters">
        <NativeSelect
          label="Context"
          size="sm"
          value={contextId}
          data={[{ value: "", label: "All contexts" }, ...[...filterIds].map((id) => ({ value: id, label: labelOf(id) }))]}
          onChange={(e) => setContextId(e.currentTarget.value)}
        />
        <Checkbox
          label="Show archived"
          checked={archived}
          onChange={(e) => setShowArchived(e.currentTarget.checked)}
        />
      </div>
      {changeError && <RefusalPanel code={changeError.code} message={changeError.message} auditRef={changeError.auditRef} />}
      {query.isPending && <Waiting text="Loading your conversations..." />}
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
          <Text c="dimmed">{archived ? HISTORY_EMPTY_ARCHIVED : HISTORY_EMPTY}</Text>
        </Paper>
      )}
      {query.data &&
        groups(query.data.items, labelOf).map((group) => (
          <section key={group.contextId} className="history-group" aria-label={group.label}>
            <h2>{group.label}</h2>
            <ul className="row-list">
              {group.items.map((c) => (
                <li key={c.conversation_id} className="history-item row" style={agentStyle(c.agent)}>
                  <span className="agent-tile agent-tile-small" aria-hidden="true">
                    <AgentIcon agent={agentLook(c.agent).id} size={16} />
                  </span>
                  <span className="row-main">
                    <Link className="row-title" to={`/c/${encodeURIComponent(c.conversation_id)}`}>
                      {c.title}
                    </Link>
                    <span className="row-meta">
                      <span className="when">last question {formatDate(c.last_turn_at)}</span>
                      <span className="count">{turnsInWords(c.turn_count)}</span>
                    </span>
                  </span>
                  <Button variant="default" size="xs" onClick={() => void change(c.conversation_id, !c.archived)}>
                    {c.archived ? "Restore" : "Archive"}
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        ))}
    </section>
  );
}
