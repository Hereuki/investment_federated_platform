// WEB-03: the event-stream reader. Events in order; a dropped connection; an error event.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FakeEventSource } from "../test/fakes";
import { STREAM, TURN_ID } from "../test/fixtures";
import { EVENT_KINDS, MAX_RECONNECTS, openTurnStream, type TurnEvent } from "./turnStream";

const URL = `/api/v1/turns/${TURN_ID}/events`;

function open() {
  const events: TurnEvent[] = [];
  const onLost = vi.fn<() => void>();
  const stream = openTurnStream(URL, { onEvent: (e) => events.push(e), onLost });
  return { events, onLost, stream, source: FakeEventSource.last() };
}

describe("turnStream (WEB-03)", () => {
  beforeEach(() => FakeEventSource.install());

  it("opens the browser's event source on the turn's events address and listens to all nine kinds", () => {
    const { source } = open();
    expect(source.url).toBe(URL);
    expect(EVENT_KINDS).toHaveLength(9);
  });

  it("hands on the events in order and closes the source on done", () => {
    const { events, source, stream } = open();
    source.emitAll(STREAM);
    expect(events.map((e) => e.seq)).toEqual(STREAM.map((e) => e.seq));
    expect(events.map((e) => e.kind)).toEqual(STREAM.map((e) => e.kind));
    expect(source.closed).toBe(true);
    expect(stream.closed).toBe(true);
  });

  it("after a dropped connection resumes with the last event id and draws no event twice (W8)", () => {
    const { events, source, onLost } = open();
    source.emitAll(STREAM.slice(0, 5));
    source.drop();
    // the browser reconnects by itself, sending Last-Event-ID: 5; no second source is opened
    expect(source.reconnects).toEqual(["5"]);
    expect(source.closed).toBe(false);
    expect(FakeEventSource.all).toHaveLength(1);
    // a server that repeats events 4 and 5 after the reconnect: both are dropped
    source.emitAll(STREAM.slice(3));
    expect(events.map((e) => e.seq)).toEqual(STREAM.map((e) => e.seq));
    expect(onLost).not.toHaveBeenCalled();
  });

  it("ignores the portal's stream_interrupted error (no id, fatal false) and lets the browser reconnect", () => {
    const { events, source, onLost } = open();
    source.emitAll(STREAM.slice(0, 3));
    source.emit("error", { turn_id: TURN_ID, seq: null, at: "x", code: "stream_interrupted", message: "m", audit_ref: null, fatal: false, can_build: false });
    source.drop();
    expect(source.reconnects).toEqual(["3"]);
    source.emitAll(STREAM.slice(3));
    expect(events.some((e) => e.kind === "error")).toBe(false);
    expect(events).toHaveLength(STREAM.length);
    expect(onLost).not.toHaveBeenCalled();
  });

  it("turns a refusal error event into a visible event, then closes on done (not a hang)", () => {
    const { events, source } = open();
    source.emit("status", { turn_id: TURN_ID, seq: 1, at: "x", code: "checking_access", detail: null }, 1);
    source.emit(
      "error",
      { turn_id: TURN_ID, seq: 2, at: "x", code: "no_build_for_time_pair", message: "No view exists for that date.", audit_ref: "evt_5f1c", fatal: true, can_build: true },
      2,
    );
    source.emit("done", { turn_id: TURN_ID, seq: 3, at: "x", status: "refused", receipt_ref: null, evidence_state: null }, 3);
    const error = events.find((e) => e.kind === "error");
    expect(error?.data.code).toBe("no_build_for_time_pair");
    expect(error?.data.can_build).toBe(true);
    expect(events.at(-1)?.kind).toBe("done");
    expect(source.closed).toBe(true);
  });

  it(`after ${MAX_RECONNECTS} reconnects without a new event closes the source and reports the loss`, () => {
    const { source, onLost } = open();
    source.emitAll(STREAM.slice(0, 2));
    for (let i = 0; i < MAX_RECONNECTS; i += 1) source.drop();
    expect(onLost).not.toHaveBeenCalled();
    expect(source.closed).toBe(false);
    source.drop();
    expect(onLost).toHaveBeenCalledTimes(1);
    expect(source.closed).toBe(true);
  });

  it("counts reconnects again from zero after a new event", () => {
    const { source, onLost } = open();
    source.emitAll(STREAM.slice(0, 2));
    for (let i = 0; i < MAX_RECONNECTS; i += 1) source.drop();
    source.emitAll(STREAM.slice(2, 3));
    for (let i = 0; i < MAX_RECONNECTS; i += 1) source.drop();
    expect(onLost).not.toHaveBeenCalled();
  });

  it("reports the loss when the browser gives up on the source (an HTTP error on reconnect)", () => {
    const { source, onLost } = open();
    source.fail();
    expect(onLost).toHaveBeenCalledTimes(1);
  });

  it("keeps at most one stream per tab: opening a second closes the first", () => {
    const first = open();
    const second = open();
    expect(first.source.closed).toBe(true);
    expect(first.stream.closed).toBe(true);
    expect(second.source.closed).toBe(false);
  });

  it("ignores data that is not one JSON object, and events after close", () => {
    const { events, source, stream } = open();
    source.emit("status", "just a string", 1);
    stream.close();
    source.emitAll(STREAM);
    expect(events).toHaveLength(0);
  });
});
