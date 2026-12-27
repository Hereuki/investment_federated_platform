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

/** The same words in French (branch 56a, web.md 4.4). */
const LOOKS_FR: Record<AgentId, Omit<AgentLook, "id" | "colour">> = {
  automatic: {
    short: "Choisit l'agent pour vous",
    reads: ["Ce que lit l'agent choisi"],
    placeholder: "Posez une question sur ce contexte",
  },
  risk: {
    short: "Expositions et indices de référence",
    reads: ["Positions", "Expositions factorielles", "Rendements des facteurs", "Indices de référence", "Liens macro"],
    placeholder: "Par exemple : quelles expositions factorielles ont le plus bougé cette semaine ?",
  },
  research: {
    short: "Émetteurs, pairs et ESG",
    reads: ["Émetteurs", "Dirigeants", "Chaîne d'approvisionnement", "Scores ESG", "Opérations"],
    placeholder: "Par exemple : quels sont les pairs d'un émetteur ?",
  },
  client: {
    short: "Clients et mandats",
    reads: ["Clients", "Mandats", "Restrictions", "Réglementations"],
    placeholder: "Par exemple : quelles restrictions s'appliquent à ce mandat ?",
  },
  trading: {
    short: "Positions et cours",
    reads: ["Positions", "Référentiel titres", "Cours de clôture", "Cours en direct"],
    placeholder: "Par exemple : quelle est notre position sur un émetteur ?",
  },
  ops: {
    short: "Fonds et produits de données",
    reads: ["Fonds", "Positions des fonds", "Réglementations", "État des produits de données"],
    placeholder: "Par exemple : quels fonds sont domiciliés au Luxembourg ?",
  },
};

export function agentId(id: string | null | undefined): AgentId {
  return (AGENT_IDS as readonly string[]).includes(id ?? "") ? (id as AgentId) : "automatic";
}

export function agentLook(id: string | null | undefined, lang: "en" | "fr" = "en"): AgentLook {
  const known = agentId(id);
  return { id: known, colour: colourName(known), ...(lang === "fr" ? LOOKS_FR : LOOKS)[known] };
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
