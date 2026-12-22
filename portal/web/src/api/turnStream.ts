// The event-stream reader of a turn (docs/contracts/api/web.md, 5.4; portal.md, section 8).
// Written by hand. It folds the events into one view of the turn; the screen draws that view.

export const EVENT_KINDS = [
  "status",
  "route",
  "evidence",
  "text",
  "citation",
  "withheld",
  "receipt",
  "error",
  "done",
] as const;

export type EventKind = (typeof EVENT_KINDS)[number];
type Data = Record<string, any>;

export interface Citation {
  marker: number;
  fact_id: string | null;
  verified: boolean;
}

export interface TurnView {
  lastSeq: number;
  progress: string | null;
  route: Data | null;
  evidence: { verified: boolean; envelope: Data }[];
  text: string | null;
  citations: Citation[];
  withheld: Data | null;
  receipt: Data | null;
  error: { code: string; message: string; audit_ref: string | null } | null;
  done: { status: string; receipt_ref: string | null; evidence_state: string | null } | null;
  lost: boolean;
}

export const emptyTurn = (): TurnView => ({
  lastSeq: 0,
  progress: null,
  route: null,
  evidence: [],
  text: null,
  citations: [],
  withheld: null,
  receipt: null,
  error: null,
  done: null,
  lost: false,
});

const BUILD_STATE: Record<string, string> = { queued: "queued", building: "building", testing: "testing", live: "ready" };

/** The progress line of a status code; null for a code the screen does not know. */
export function progressLine(code: string, detail: Data | null): string | null {
  switch (code) {
    case "checking_access":
      return "Checking your access...";
    case "access_confirmed":
      return `Access confirmed for ${detail?.label ?? "this working context"}.`;
    case "build_requested":
    case "build_progress":
      return `Building a view for that date: ${BUILD_STATE[detail?.state] ?? "queued"}. This takes minutes.`;
    case "reading_view":
      return `Reading the view built on ${formatUtc(detail?.built_at)}.`;
    case "calling_operation":
      return `Looking up: ${detail?.summary ?? detail?.operation ?? ""}`;
    case "writing_answer":
      return `Writing the answer with the ${detail?.route === "hosted" ? "hosted" : "local"} model...`;
    case "filing_answer":
      return "Checking the evidence and recording the answer...";
    default:
      return null;
  }
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function formatUtc(value: string | null | undefined): string {
  if (!value) return "an unknown date";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()} ${hh}:${mm} UTC`;
}

/** One event into the view. Events whose seq is not greater than the last one are dropped. */
export function applyEvent(view: TurnView, kind: string, data: Data): TurnView {
  const seq = typeof data.seq === "number" ? data.seq : null;
  if (seq !== null && seq <= view.lastSeq) return view;
  const next: TurnView = { ...view, lastSeq: seq ?? view.lastSeq };
  switch (kind) {
    case "status": {
      const line = progressLine(String(data.code), data.detail ?? null);
      return line === null ? next : { ...next, progress: line };
    }
    case "route":
      return { ...next, route: data };
    case "evidence":
      return { ...next, evidence: [...view.evidence, { verified: Boolean(data.verified), envelope: data.envelope }] };
    case "text":
      return { ...next, text: String(data.text) };
    case "citation":
      return {
        ...next,
        citations: [...view.citations, { marker: data.marker, fact_id: data.fact_id ?? null, verified: Boolean(data.verified) }],
      };
    case "withheld":
      return { ...next, withheld: data };
    case "receipt":
      return { ...next, receipt: data };
    case "error":
      if (data.fatal === false) return view; // stream_interrupted: the reader reconnects
      return { ...next, error: { code: data.code, message: data.message, audit_ref: data.audit_ref ?? null } };
    case "done":
      return {
        ...next,
        progress: null,
        done: { status: data.status, receipt_ref: data.receipt_ref ?? null, evidence_state: data.evidence_state ?? null },
      };
    default:
      return view;
  }
}

interface SourceLike {
  addEventListener(kind: string, listener: (event: MessageEvent) => void): void;
  close(): void;
  onerror: ((event: Event) => void) | null;
  onopen: ((event: Event) => void) | null;
}

export type SourceFactory = (url: string) => SourceLike;

const MAX_SILENT_RECONNECTS = 5;

/** Opens the stream; calls onChange with every new view. Returns a function that closes it. */
export function openTurnStream(
  url: string,
  onChange: (view: TurnView) => void,
  makeSource: SourceFactory = (u) => new EventSource(u, { withCredentials: true }),
): () => void {
  let view = emptyTurn();
  let reconnects = 0;
  const source = makeSource(url);
  for (const kind of EVENT_KINDS) {
    source.addEventListener(kind, (event: MessageEvent) => {
      let data: Data;
      try {
        data = JSON.parse(String(event.data));
      } catch {
        return;
      }
      const updated = applyEvent(view, kind, data);
      if (updated === view) return;
      reconnects = 0;
      view = updated;
      if (kind === "done") source.close();
      onChange(view);
    });
  }
  source.onerror = () => {
    if (view.done) return;
    reconnects += 1;
    if (reconnects > MAX_SILENT_RECONNECTS) {
      source.close();
      view = { ...view, lost: true };
      onChange(view);
    }
  };
  return () => source.close();
}
