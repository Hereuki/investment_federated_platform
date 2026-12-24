// One look per agent (branch 38): a colour, an icon, a short line, what the agent reads and a
// hint for the question box, all from the agent's id. Nothing here is asked of the platform:
// which agents a person sees, their names and their descriptions still come from the context
// (GET /api/v1/contexts), and an id this file does not know gets the look of "Automatic".

import type { CSSProperties } from "react";
import { AGENT_IDS, colourName, type AgentId } from "./palette";

export interface AgentLook {
  id: AgentId;
  /** The Mantine colour name (Send button, badges). */
  colour: string;
  short: string;
  reads: string[];
  placeholder: string;
}

const LOOKS: Record<AgentId, Omit<AgentLook, "id" | "colour">> = {
  automatic: {
    short: "Picks the agent for you",
    reads: ["Whatever the chosen agent reads"],
    placeholder: "Ask anything about this context",
  },
  risk: {
    short: "Exposures and benchmarks",
    reads: ["Holdings", "Factor exposures", "Factor returns", "Benchmarks", "Macro links"],
    placeholder: "For example: which factor exposures moved most this week?",
  },
  research: {
    short: "Issuers, peers and ESG",
    reads: ["Issuers", "Officers", "Supply chain", "ESG scores", "Deal events"],
    placeholder: "For example: who are the peers of an issuer?",
  },
  client: {
    short: "Clients and mandates",
    reads: ["Clients", "Mandates", "Restrictions", "Regulations"],
    placeholder: "For example: which restrictions apply to this mandate?",
  },
  trading: {
    short: "Positions and prices",
    reads: ["Positions", "Security master", "Closing prices", "Live prices"],
    placeholder: "For example: what is our position in an issuer?",
  },
  ops: {
    short: "Funds and data products",
    reads: ["Funds", "Fund holdings", "Regulations", "Data product state"],
    placeholder: "For example: which funds are domiciled in Luxembourg?",
  },
};

export function agentId(id: string | null | undefined): AgentId {
  return (AGENT_IDS as readonly string[]).includes(id ?? "") ? (id as AgentId) : "automatic";
}

export function agentLook(id: string | null | undefined): AgentLook {
  const known = agentId(id);
  return { id: known, colour: colourName(known), ...LOOKS[known] };
}

/** The CSS variables of an agent's look, for the element that wraps it (styles.css uses them). */
export function agentStyle(id: string | null | undefined): CSSProperties {
  const a = agentId(id);
  return {
    "--agent-accent": `var(--ifp-agent-${a}-accent)`,
    "--agent-soft": `var(--ifp-agent-${a}-soft)`,
    "--agent-line": `var(--ifp-agent-${a}-line)`,
    "--agent-ink": `var(--ifp-agent-${a}-ink)`,
  } as CSSProperties;
}
