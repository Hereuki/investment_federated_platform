// The card of one turn (branch 38): a head with the agent's icon tile, the agent chip (or the
// agent's name) and, on the right, the evidence banner; the body; a footer for feedback and pin.
// The agent's look (colour, icon) comes from its id (src/theme/agents.ts).

import { Paper } from "@mantine/core";
import type { ReactNode } from "react";
import { agentLook, agentStyle } from "../theme/agents";
import { AgentIcon } from "../theme/icons";

export function TurnCard({
  agent,
  head,
  right,
  footer,
  children,
  className,
}: {
  agent: string | null | undefined;
  head?: ReactNode;
  right?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const look = agentLook(agent);
  return (
    <Paper
      component="article"
      withBorder
      radius="lg"
      className={className ? `turn-card ${className}` : "turn-card"}
      data-agent={look.id}
      style={agentStyle(agent)}
    >
      <div className="turn-card-head">
        <span className="agent-tile">
          <AgentIcon agent={look.id} />
        </span>
        <div className="turn-card-chip">{head}</div>
        {right && <div className="turn-card-right">{right}</div>}
      </div>
      <div className="turn-card-body">{children}</div>
      {footer && <div className="turn-card-footer">{footer}</div>}
    </Paper>
  );
}
