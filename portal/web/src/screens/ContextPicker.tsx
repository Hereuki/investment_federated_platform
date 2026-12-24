// The context picker (web.md 5.2): "Where are you working?", one card per context.
// Choosing a card keeps the choice in memory, calls PUT /api/v1/contexts/last and opens /ask.
// Branch 38: cards in the Mantine look, the barrier as a badge and each agent with its icon.

import { Badge, Paper, Text, Title, UnstyledButton } from "@mantine/core";
import { useState } from "react";
import { useNavigate } from "react-router";
import type { Me } from "../api/generated/model";
import { rememberContext } from "../api/portal";
import { BarrierBadge, CellSwitch } from "../components/Frame";
import { RefusalPanel } from "../components/RefusalPanel";
import { Waiting } from "../components/Waiting";
import { useMemory } from "../state/memory";
import { useContexts } from "../state/queries";
import { asApiError } from "../state/sendTurn";
import { agentLook, agentStyle } from "../theme/agents";
import { AgentIcon } from "../theme/icons";

export function ContextPicker({ me }: { me: Me }) {
  const contexts = useContexts({ refetchOnMount: "always" });
  const { chooseContext } = useMemory();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);

  const choose = async (contextId: string) => {
    setBusy(true);
    chooseContext(contextId);
    try {
      await rememberContext(contextId);
    } catch (e) {
      // Only a hint for the next visit: the choice in memory still holds.
      const err = asApiError(e);
      if (err.code === "unauthenticated") return;
    } finally {
      setBusy(false);
    }
    navigate("/ask");
  };

  if (contexts.isPending) return <Waiting text="Loading your working contexts..." />;
  if (contexts.isError) {
    const err = asApiError(contexts.error);
    return (
      <RefusalPanel code={err.code} message={err.message} auditRef={err.auditRef} onAction={() => void contexts.refetch()} />
    );
  }

  const items = contexts.data.items;
  return (
    <section className="contexts">
      <Title order={1} className="page-title">
        Where are you working?
      </Title>
      <Text c="dimmed" className="page-lead">
        Choose a working context. Every question is checked against it.
      </Text>
      {items.length === 0 ? (
        <Paper withBorder radius="lg" p="lg" className="empty">
          <p>
            You have no working context in the {me.region} cell. Your entitlements are managed in the sign-in
            service.
          </p>
          <CellSwitch me={me} />
        </Paper>
      ) : (
        <ul className="cards">
          {items.map((c) => (
            <li key={c.context_id}>
              <UnstyledButton className="card" disabled={busy} onClick={() => void choose(c.context_id)}>
                <span className="card-head">
                  <span className="card-title">{c.label}</span>
                  {c.last_used && (
                    <Badge component="span" variant="light" color="ops" radius="sm" className="last-used">
                      last used
                    </Badge>
                  )}
                </span>
                <span className="card-line">
                  Region {c.region} - <BarrierBadge barrier={c.barrier} />
                </span>
                <span className="card-line card-agents">
                  Agents:{" "}
                  {c.agents.map((a, i) => (
                    <span key={a.agent} className="card-agent" style={agentStyle(a.agent)}>
                      <span className="agent-dot" aria-hidden="true">
                        <AgentIcon agent={agentLook(a.agent).id} size={12} stroke={2.4} />
                      </span>
                      {a.display_name}
                      {i < c.agents.length - 1 ? ", " : ""}
                    </span>
                  ))}
                </span>
              </UnstyledButton>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
