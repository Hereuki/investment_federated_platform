import { describe, expect, it } from "vitest";
import { applyEvent, emptyTurn, openTurnStream } from "./turnStream";
import type { TurnView } from "./turnStream";

const T = "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f";
const ev = (seq: number, extra: Record<string, unknown>) => ({ turn_id: T, seq, at: "2026-12-21T09:14:40Z", ...extra });

class FakeSource {
  listeners = new Map<string, (e: MessageEvent) => void>();
  closed = false;
  onerror: ((e: Event) => void) | null = null;
  onopen: ((e: Event) => void) | null = null;
  constructor(readonly url: string) {}
  addEventListener(kind: string, listener: (e: MessageEvent) => void) {
    this.listeners.set(kind, listener);
  }
  close() {
    this.closed = true;
  }
  emit(kind: string, data: unknown) {
    this.listeners.get(kind)?.({ data: JSON.stringify(data) } as MessageEvent);
  }
}

describe("applyEvent", () => {
  it("replaces the progress line and ignores unknown status codes", () => {
    let v = applyEvent(emptyTurn(), "status", ev(1, { code: "checking_access", detail: null }));
    expect(v.progress).toBe("Checking your access...");
    v = applyEvent(v, "status", ev(2, { code: "something_new", detail: null }));
    expect(v.progress).toBe("Checking your access...");
    v = applyEvent(v, "status", ev(3, { code: "calling_operation", detail: { operation: "x", summary: "Factor exposures of one portfolio." } }));
    expect(v.progress).toBe("Looking up: Factor exposures of one portfolio.");
  });

  it("drops an event whose seq is not greater than the last one", () => {
    const v = applyEvent(emptyTurn(), "text", ev(5, { text: "first" }));
    expect(applyEvent(v, "text", ev(5, { text: "again" }))).toBe(v);
    expect(applyEvent(v, "text", ev(4, { text: "older" }))).toBe(v);
  });

  it("collects the answer and ends on done", () => {
    let v: TurnView = emptyTurn();
    v = applyEvent(v, "evidence", ev(1, { verified: true, envelope: { envelope_id: "env_1", facts: [] } }));
    v = applyEvent(v, "text", ev(2, { text: "Value at 0.42 [1]." }));
    v = applyEvent(v, "citation", ev(3, { marker: 1, fact_id: "env_1:1", verified: true }));
    v = applyEvent(v, "receipt", ev(4, { audit_ref: "evt_1", evidence_state: "verified" }));
    v = applyEvent(v, "done", ev(5, { status: "answered", receipt_ref: "evt_1", evidence_state: "verified" }));
    expect(v.text).toBe("Value at 0.42 [1].");
    expect(v.citations).toEqual([{ marker: 1, fact_id: "env_1:1", verified: true }]);
    expect(v.done?.status).toBe("answered");
    expect(v.progress).toBeNull();
  });

  it("shows a fatal error and ignores the portal's stream_interrupted", () => {
    let v = applyEvent(emptyTurn(), "error", { turn_id: T, seq: null, code: "stream_interrupted", fatal: false });
    expect(v.error).toBeNull();
    v = applyEvent(v, "error", ev(3, { code: "not_entitled", message: "No.", audit_ref: "evt_9", fatal: true }));
    expect(v.error).toEqual({ code: "not_entitled", message: "No.", audit_ref: "evt_9" });
  });
});

describe("openTurnStream", () => {
  it("listens to the nine kinds and closes the source on done", () => {
    let source: FakeSource | null = null;
    const views: TurnView[] = [];
    openTurnStream("/api/v1/turns/x/events", (v) => views.push(v), (url) => (source = new FakeSource(url)));
    expect([...source!.listeners.keys()].sort()).toEqual(
      ["citation", "done", "error", "evidence", "receipt", "route", "status", "text", "withheld"],
    );
    source!.emit("status", ev(1, { code: "checking_access", detail: null }));
    source!.emit("status", ev(1, { code: "filing_answer", detail: null })); // a repeat after a reconnect
    source!.emit("done", ev(2, { status: "answered", receipt_ref: "evt_1", evidence_state: "verified" }));
    expect(views.length).toBe(2);
    expect(source!.closed).toBe(true);
  });

  it("gives up after five reconnects without a new event", () => {
    let source: FakeSource | null = null;
    let last: TurnView | null = null;
    openTurnStream("/x", (v) => (last = v), (url) => (source = new FakeSource(url)));
    for (let i = 0; i < 5; i++) source!.onerror?.(new Event("error"));
    expect(source!.closed).toBe(false);
    source!.onerror?.(new Event("error"));
    expect(source!.closed).toBe(true);
    expect(last!.lost).toBe(true);
  });
});
