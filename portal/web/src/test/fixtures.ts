// Example bodies, taken from docs/contracts/api/portal.md (7.2, 7.3, 7.4, 7.5, 8.3).

import type { ContextList, ConversationDetail, Me, SuggestionList, TurnCreated, TurnRead } from "../api/generated/model";

export const TURN_ID = "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f";
export const CONVERSATION_ID = "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90";
export const AUDIT_REF = "evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6";
export const ENVELOPE_ID = "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e";
export const QUESTION = "What are the largest factor exposures of mandate M-EU-001?";

export const ME_EU: Me = {
  signed_in: true,
  user: {
    sub: "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
    username: "rob.risk",
    display_name: "Rob Risk",
    job_roles: ["risk-analyst"],
  },
  cell: "eu",
  region: "EU",
  cells: [
    { cell: "eu", region: "EU", url: "http://localhost:8080", current: true },
    { cell: "us", region: "US", url: "http://localhost:8081", current: false },
  ],
  areas: { steward: false, oversight: false },
  session: {
    auth_time: "2026-12-21T09:10:00Z",
    idle_expires_at: "2026-12-21T09:45:02Z",
    expires_at: "2026-12-21T17:10:00Z",
  },
  csrf: { cookie: "ifp_eu_csrf", header: "X-CSRFToken" },
  sign_in_url: "/api/v1/auth/login",
};

export const ME_US: Me = {
  ...ME_EU,
  cell: "us",
  region: "US",
  cells: [
    { cell: "eu", region: "EU", url: "http://localhost:8080", current: false },
    { cell: "us", region: "US", url: "http://localhost:8081", current: true },
  ],
  csrf: { cookie: "ifp_us_csrf", header: "X-CSRFToken" },
};

export const ME_SIGNED_OUT: Me = {
  ...ME_EU,
  signed_in: false,
  user: null,
  session: null,
  areas: { steward: false, oversight: false },
};

const riskAgent = (route: "local" | "hosted" | "none", engine: string | null = "llama") => ({
  agent: "risk",
  display_name: "Risk agent",
  description: "Holdings, factor exposures, benchmarks and macro links of a mandate.",
  default: true,
  view: { state: "live" as const, built_at: "2026-12-21T08:40:58Z", max_age_hours: 168 },
  model_route: { route, engine, rule: "walled-or-resident", hosted_configured: false },
});

export const CONTEXTS: ContextList = {
  items: [
    {
      context_id: "eu-m001",
      label: "Mandate M-EU-001 (EU)",
      region: "EU",
      barrier: "mandate",
      walls: [{ id: "M-EU-001", kind: "mandate", label: "Mandate M-EU-001" }],
      agents: [riskAgent("local")],
      automatic_model_routes: ["local"],
      cross_region: [],
      last_used: true,
    },
    {
      context_id: "eu-public",
      label: "Public (EU)",
      region: "EU",
      barrier: "none",
      walls: [],
      agents: [
        {
          agent: "research",
          display_name: "Research agent",
          description: "Issuers, sectors, people, ESG and supply chains.",
          default: true,
          view: { state: "live", built_at: "2026-12-21T08:38:02Z", max_age_hours: 168 },
          model_route: { route: "local", engine: "llama", rule: "public-global", hosted_configured: false },
        },
      ],
      automatic_model_routes: ["local"],
      cross_region: [],
      last_used: false,
    },
  ],
  next_cursor: null,
};

export function contextsWith(route: "local" | "hosted" | "none", engine: string | null = "llama"): ContextList {
  const first = CONTEXTS.items[0];
  return {
    items: [
      {
        ...first,
        agents: [riskAgent(route, engine)],
        automatic_model_routes: route === "none" ? [] : [route],
      },
    ],
    next_cursor: null,
  };
}

export const SUGGESTIONS: SuggestionList = {
  items: [
    { id: "risk-q1", agent: "risk", question: QUESTION },
    { id: "risk-q3", agent: "risk", question: "What is the value of the M-EU-001 portfolio and what is it measured against?" },
  ],
  next_cursor: null,
};

const ROUTE = {
  agent: "risk",
  display_name: "Risk agent",
  routed: "automatic" as const,
  reason_code: "role_default",
  alternatives: [],
  model_route: { route: "local" as const, engine: "llama", rule: "walled-or-resident", hosted_configured: false },
};

export const TURN_CREATED: TurnCreated = {
  turn_id: TURN_ID,
  conversation_id: CONVERSATION_ID,
  seq: 1,
  status: "running",
  context: { context_id: "eu-m001", label: "Mandate M-EU-001 (EU)", region: "EU" },
  route: ROUTE,
  time: { mode: "latest" },
  title: "Risk agent - Mandate M-EU-001 (EU) - 21 Dec 2026",
  events_url: `/api/v1/turns/${TURN_ID}/events`,
};

export function conversation(status: string): ConversationDetail {
  return {
    conversation_id: CONVERSATION_ID,
    title: "Risk agent - Mandate M-EU-001 (EU) - 21 Dec 2026",
    context_id: "eu-m001",
    agent: "risk",
    time: { mode: "latest" },
    created_at: "2026-12-21T09:14:40Z",
    last_turn_at: "2026-12-21T09:14:40Z",
    archived: false,
    turns: [
      { turn_id: TURN_ID, seq: 1, status, receipt_ref: status === "answered" ? AUDIT_REF : null, created_at: "2026-12-21T09:14:40Z", pinned: false },
    ],
  };
}

export const FACT = {
  fact_id: `${ENVELOPE_ID}:1`,
  statement: "The M-EU-001 portfolio has an exposure of 0.42 to the Value factor.",
  subject: { class: "ifp:FactorExposure", id: "FEX-PRT-EU-M001-FAC-VALUE", label: "PRT-EU-M001 / Value" },
  values: { portfolio: "PRT-EU-M001", factor: "FAC-VALUE", exposure: "0.42" },
  provenance: {
    data_product: "derived.factor_exposures",
    owner: "risk-data",
    valid_from: "2026-12-18",
    valid_to: null,
    known_at: "2026-12-18T18:00:00Z",
    quality_score: "1.000",
    freshness_ok: true,
    synthetic: true,
  },
  live: false,
};

export const ENVELOPE = {
  envelope_id: ENVELOPE_ID,
  kind: "graph",
  cell: "eu",
  region: "EU",
  signer: "query-api",
  issued_at: "2026-12-21T09:14:43Z",
  session_id: "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b",
  run_id: "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b",
  audit_ref: "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b",
  operation: { contract: "risk", name: "portfolio_factor_exposures", template_version: "1.0.0", surface: "rest" },
  build: {
    build_id: "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
    manifest_ref: "sha256:1f0e",
    projection: "risk",
    wall_scope: "eu-m001",
    synthetic: true,
    resident: true,
    built_at: "2026-12-21T08:40:58Z",
  },
  time_pair: { mode: "latest", as_of: "2026-12-18", known_at: "2026-12-21T08:40:11Z" },
  versions: { contract: "1.0.0", ontology: "1.0.0", mapping: "sha256:aa11", policy: "sha256:bb22", release: "sha256:cc33" },
  facts: [FACT],
  withheld: { items_outside_view: 117, standing_restriction_notice: false },
  truncated: false,
  origin: null,
};

export const ANSWER_TEXT = "The largest factor exposure of the M-EU-001 portfolio is Value at 0.42 [1].";

export const RECEIPT = {
  audit_ref: AUDIT_REF,
  evidence_state: "verified",
  dropped_items: 0,
  model: { route: "local", engine: "llama", name: "Qwen3-4B-Q4_K_M", ran_in: "EU cell", plan_mode: "guided" },
  operations: [
    { contract: "risk", name: "portfolio_factor_exposures", template_version: "1.0.0", surface: "rest", audit_ref: "evt_9e8d" },
  ],
  builds: [{ build_id: "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", built_at: "2026-12-21T08:40:58Z", age_seconds: 2073, max_age_seconds: 604800 }],
  versions: { contract: "1.0.0", ontology: "1.0.0", mapping: "sha256:aa11", policy: "sha256:bb22", release: "sha256:cc33" },
  cross_region: null,
};

const at = "2026-12-21T09:15:31Z";
export interface StreamEvent {
  seq: number;
  kind: string;
  data: Record<string, unknown>;
}

const ev = (seq: number, kind: string, data: Record<string, unknown>): StreamEvent => ({
  seq,
  kind,
  data: { turn_id: TURN_ID, seq, at, ...data },
});

/** The complete stream of portal.md 8.3. */
export const STREAM: StreamEvent[] = [
  ev(1, "status", { code: "checking_access", detail: null }),
  ev(2, "route", ROUTE),
  ev(3, "status", { code: "access_confirmed", detail: { context_id: "eu-m001", label: "Mandate M-EU-001 (EU)" } }),
  ev(4, "status", { code: "reading_view", detail: { built_at: "2026-12-21T08:40:58Z" } }),
  ev(5, "status", {
    code: "calling_operation",
    detail: { operation: "portfolio_factor_exposures", summary: "Factor exposures of one portfolio." },
  }),
  ev(6, "status", { code: "writing_answer", detail: { route: "local" } }),
  ev(7, "status", { code: "filing_answer", detail: null }),
  ev(8, "evidence", { verified: true, envelope: ENVELOPE }),
  ev(9, "text", { text: ANSWER_TEXT }),
  ev(10, "citation", { marker: 1, fact_id: `${ENVELOPE_ID}:1`, verified: true }),
  ev(11, "withheld", { items_outside_view: 117, standing_restriction_notice: false, sources_left_out: [] }),
  ev(12, "receipt", RECEIPT),
  ev(13, "done", { status: "answered", receipt_ref: AUDIT_REF, evidence_state: "verified" }),
];

export function turnRead(overrides: Record<string, unknown> = {}): TurnRead {
  return {
    turn: {
      turn_id: TURN_ID,
      conversation_id: CONVERSATION_ID,
      seq: 1,
      status: "answered",
      content_state: "shown",
      context: { context_id: "eu-m001", label: "Mandate M-EU-001 (EU)", region: "EU" },
      route: ROUTE,
      time: { mode: "latest" },
      question: QUESTION,
      answer: { text: ANSWER_TEXT, citations: [{ marker: 1, fact_id: `${ENVELOPE_ID}:1`, verified: true }] },
      evidence: [{ verified: true, envelope: ENVELOPE }],
      withheld: { items_outside_view: 117, standing_restriction_notice: false, sources_left_out: [] },
      receipt: RECEIPT,
      refusal: null,
      created_at: "2026-12-21T09:14:40Z",
      finished_at: "2026-12-21T09:15:31Z",
      ...overrides,
    },
    pinned: false,
    feedback: null,
  };
}
