// The content of an answer: what the OpenAPI document leaves open ("passed through").
// Shapes: portal.md 7.4 and 8.1; the envelope and its facts: tokens.md 4.3 and 4.4.
// Every reader here is defensive: a field the application does not know is ignored, a
// missing one gets a safe empty value (web.md, section 10).

export interface Provenance {
  data_product: string | null;
  owner: string | null;
  valid_from: string | null;
  valid_to: string | null;
  known_at: string | null;
  quality_score: string | null;
  freshness_ok: boolean;
  synthetic: boolean;
}

export interface Fact {
  fact_id: string;
  statement: string;
  subject: { class: string | null; id: string | null; label: string | null };
  values: Record<string, string | number | boolean | null>;
  provenance: Provenance;
  live: boolean;
  /** tokens.md 4.4 (branch 41): [] for an ordinary fact, ["derived"] for a value computed at
   * question time (reach, path, community, neighbour similarity), ["derived", "model-derived"] for
   * a similarity by embedding, ["plan"] for a fact of a query plan (branch 56b). Any other text is
   * dropped; a missing field (older envelopes) is []. */
  marks: FactMark[];
}

export type FactMark = "derived" | "model-derived" | "plan";
const FACT_MARKS: readonly string[] = ["derived", "model-derived", "plan"];

export interface TimePair {
  mode: string;
  as_of: string | null;
  known_at: string | null;
}

export interface Envelope {
  envelope_id: string;
  kind: string;
  time_pair: TimePair | null;
  facts: Fact[];
  origin: { cell: string; region: string } | null;
  /** tokens.md 4.3 `completion` (branch 41): a traversal that stopped (at the budget or at the
   * node cap) and the steps it reached. Null when complete, not a traversal, or missing. */
  stopped: { reason: "budget" | "node_cap" | null; steps: number } | null;
  /** docs/contracts/query-plans.md 7 (branch 56b): the canonical plan of an answer built for the
   * question, as indented JSON text; null for an approved query. */
  plan: string | null;
}

export interface EvidenceItem {
  verified: boolean;
  envelope: Envelope;
}

export interface Citation {
  marker: number;
  fact_id: string;
  verified: boolean;
}

export interface Withheld {
  items_outside_view: number;
  standing_restriction_notice: boolean;
  sources_left_out: string[];
}

export interface ReceiptModel {
  route: string | null;
  engine: string | null;
  name: string | null;
  ran_in: string | null;
  plan_mode: string | null;
}

export interface ReceiptOperation {
  contract: string | null;
  name: string;
  template_version: string | null;
}

export interface ReceiptBuild {
  build_id: string | null;
  built_at: string | null;
  age_seconds: number | null;
  max_age_seconds: number | null;
}

export interface Receipt {
  audit_ref: string;
  evidence_state: "verified" | "incomplete";
  dropped_items: number;
  model: ReceiptModel;
  operations: ReceiptOperation[];
  builds: ReceiptBuild[];
  versions: Record<string, string>;
}

export interface Refusal {
  code: string;
  message: string;
  audit_ref: string | null;
  can_build: boolean;
}

type Obj = Record<string, unknown>;

function obj(value: unknown): Obj | null {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Obj) : null;
}

function str(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function readValues(value: unknown): Fact["values"] {
  const out: Fact["values"] = {};
  const source = obj(value);
  if (!source) return out;
  for (const [key, v] of Object.entries(source)) {
    if (v === null || typeof v === "string" || typeof v === "number" || typeof v === "boolean") {
      out[key] = v;
    }
  }
  return out;
}

export function readFact(value: unknown): Fact | null {
  const f = obj(value);
  const factId = str(f?.fact_id);
  if (!f || !factId) return null;
  const subject = obj(f.subject);
  const p = obj(f.provenance);
  return {
    fact_id: factId,
    statement: str(f.statement) ?? "",
    subject: { class: str(subject?.class), id: str(subject?.id), label: str(subject?.label) },
    values: readValues(f.values),
    provenance: {
      data_product: str(p?.data_product),
      owner: str(p?.owner),
      valid_from: str(p?.valid_from),
      valid_to: str(p?.valid_to),
      known_at: str(p?.known_at),
      quality_score: str(p?.quality_score),
      freshness_ok: p?.freshness_ok === true,
      synthetic: p?.synthetic === true,
    },
    live: f.live === true,
    marks: list(f.marks).filter((x): x is FactMark => typeof x === "string" && FACT_MARKS.includes(x)),
  };
}

export function readEvidenceItem(value: unknown): EvidenceItem | null {
  const item = obj(value);
  const e = obj(item?.envelope);
  const id = str(e?.envelope_id);
  if (!item || !e || !id) return null;
  const tp = obj(e.time_pair);
  const origin = obj(e.origin);
  return {
    verified: item.verified === true,
    envelope: {
      envelope_id: id,
      kind: str(e.kind) ?? "",
      time_pair: tp ? { mode: str(tp.mode) ?? "", as_of: str(tp.as_of), known_at: str(tp.known_at) } : null,
      facts: list(e.facts).map(readFact).filter((x): x is Fact => x !== null),
      origin: origin ? { cell: str(origin.cell) ?? "", region: str(origin.region) ?? "" } : null,
      stopped: stoppedOf(e.completion),
      plan: planOf(e.operation),
    },
  };
}

/** The canonical plan of `operation.plan` (query-plans.md 7) as indented JSON, or null. */
function planOf(value: unknown): string | null {
  const plan = obj(obj(value)?.plan);
  const canonical = obj(plan?.canonical);
  if (!canonical) return null;
  try {
    return JSON.stringify(canonical, null, 2);
  } catch {
    return null;
  }
}

/** An envelope's `completion` {state, reason, steps_reached}: set only when the state is "stopped". */
function stoppedOf(value: unknown): Envelope["stopped"] {
  const c = obj(value);
  if (!c || c.state !== "stopped") return null;
  const steps = num(c.steps_reached);
  const reason = c.reason === "budget" || c.reason === "node_cap" ? c.reason : null;
  return { reason, steps: steps === null ? 0 : Math.max(0, Math.trunc(steps)) };
}

export function readCitation(value: unknown): Citation | null {
  const c = obj(value);
  const marker = num(c?.marker);
  const factId = str(c?.fact_id);
  if (!c || marker === null || !factId) return null;
  return { marker, fact_id: factId, verified: c.verified === true };
}

/** Counts only: every other field of the object is dropped here (web.md 5.5, fix B5). */
export function readWithheld(value: unknown): Withheld | null {
  const w = obj(value);
  if (!w) return null;
  return {
    items_outside_view: Math.max(0, Math.trunc(num(w.items_outside_view) ?? 0)),
    standing_restriction_notice: w.standing_restriction_notice === true,
    sources_left_out: list(w.sources_left_out).filter((x): x is string => typeof x === "string"),
  };
}

/** A receipt needs an audit reference and an evidence state; anything less is no receipt. */
export function readReceipt(value: unknown): Receipt | null {
  const r = obj(value);
  const auditRef = str(r?.audit_ref);
  const state = r?.evidence_state;
  if (!r || !auditRef || (state !== "verified" && state !== "incomplete")) return null;
  const m = obj(r.model);
  const versions: Record<string, string> = {};
  for (const [key, v] of Object.entries(obj(r.versions) ?? {})) {
    if (typeof v === "string") versions[key] = v;
  }
  return {
    audit_ref: auditRef,
    evidence_state: state,
    dropped_items: Math.max(0, num(r.dropped_items) ?? 0),
    model: {
      route: str(m?.route),
      engine: str(m?.engine),
      name: str(m?.name),
      ran_in: str(m?.ran_in),
      plan_mode: str(m?.plan_mode),
    },
    operations: list(r.operations)
      .map(obj)
      .filter((o): o is Obj => o !== null && typeof o.name === "string")
      .map((o) => ({ contract: str(o.contract), name: o.name as string, template_version: str(o.template_version) })),
    builds: list(r.builds)
      .map(obj)
      .filter((b): b is Obj => b !== null)
      .map((b) => ({
        build_id: str(b.build_id),
        built_at: str(b.built_at),
        age_seconds: num(b.age_seconds),
        max_age_seconds: num(b.max_age_seconds),
      })),
    versions,
  };
}

export function readRefusal(value: unknown): Refusal | null {
  const r = obj(value);
  const code = str(r?.code);
  if (!r || !code) return null;
  return { code, message: str(r.message) ?? "", audit_ref: str(r.audit_ref), can_build: r.can_build === true };
}

/** The answer of record: text with markers [n], and one citation per marker. */
export interface AnswerContent {
  text: string;
  citations: Citation[];
}

export function readAnswer(value: unknown): AnswerContent | null {
  const a = obj(value);
  const text = str(a?.text);
  if (!a || text === null) return null;
  return { text, citations: list(a.citations).map(readCitation).filter((c): c is Citation => c !== null) };
}

/** A finished, filed answer: drawn only when text AND receipt exist (fix A3). */
export interface FiledAnswer {
  question: string | null;
  answer: AnswerContent;
  evidence: EvidenceItem[];
  withheld: Withheld | null;
  receipt: Receipt;
}
