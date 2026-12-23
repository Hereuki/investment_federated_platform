// The event-stream reader of a turn, written by hand (web.md 5.4, portal.md section 8).
//
// - The browser's own EventSource on /api/v1/turns/{turn_id}/events. The browser reconnects
//   by itself and sends Last-Event-ID; this reader never opens a second source for a turn.
// - One listener per event kind (nine kinds). Events whose seq is not greater than the last
//   one seen are dropped, so nothing is drawn twice after a reconnect.
// - An `error` event without an id (the portal's own `stream_interrupted`, fatal false) is
//   not shown: the browser reconnects and the stream resumes.
// - `done` closes the source.
// - After five reconnects without a new event the source is closed and onLost is called
//   ("The connection was lost", "Reload answer"). A source the browser gave up on (an HTTP
//   error, a wrong content type) is reported the same way.
// - At most one stream is open per tab: opening one closes the one before.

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

export type TurnEventKind = (typeof EVENT_KINDS)[number];

export interface TurnEvent {
  kind: TurnEventKind;
  seq: number | null;
  data: Record<string, unknown>;
}

export interface TurnStreamHandlers {
  onEvent: (event: TurnEvent) => void;
  onLost: () => void;
}

/** The part of the browser's EventSource this reader uses (a fake one in the tests). */
export interface EventSourceLike {
  readonly readyState: number;
  addEventListener(type: string, listener: (event: Event) => void): void;
  close(): void;
}

export type EventSourceFactory = (url: string) => EventSourceLike;

export const MAX_RECONNECTS = 5;

const CLOSED = 2;

export interface TurnStream {
  close: () => void;
  readonly closed: boolean;
}

let current: TurnStream | null = null;

const browserEventSource: EventSourceFactory = (url) => new EventSource(url, { withCredentials: false });

let defaultFactory: EventSourceFactory = browserEventSource;

/** Tests put a fake event source here; null puts the browser's back. */
export function setEventSourceFactory(factory: EventSourceFactory | null): void {
  defaultFactory = factory ?? browserEventSource;
}

function isServerEvent(event: Event): event is MessageEvent<string> {
  return typeof (event as MessageEvent).data === "string";
}

export function openTurnStream(
  url: string,
  handlers: TurnStreamHandlers,
  factory: EventSourceFactory = defaultFactory,
): TurnStream {
  current?.close();

  const source = factory(url);
  let lastSeq = 0;
  let reconnects = 0;
  let closed = false;

  const stream: TurnStream = {
    close() {
      if (closed) return;
      closed = true;
      source.close();
      if (current === stream) current = null;
    },
    get closed() {
      return closed;
    },
  };
  current = stream;

  const lost = () => {
    if (closed) return;
    stream.close();
    handlers.onLost();
  };

  const onServerEvent = (kind: TurnEventKind, event: MessageEvent<string>) => {
    if (closed) return;
    let parsed: unknown;
    try {
      parsed = JSON.parse(event.data);
    } catch {
      return; // not one JSON object: ignored, like an unknown event
    }
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) return;
    const data = parsed as Record<string, unknown>;
    const seq = typeof data.seq === "number" ? data.seq : null;

    if (kind === "error" && (seq === null || data.fatal === false)) {
      // stream_interrupted (no id, fatal false): never shown; the browser reconnects and
      // resumes after the last id it saw.
      return;
    }
    if (seq !== null) {
      if (seq <= lastSeq) return; // seen before this reconnect
      lastSeq = seq;
    }
    reconnects = 0;
    if (kind === "done") stream.close();
    handlers.onEvent({ kind, seq, data });
  };

  for (const kind of EVENT_KINDS) {
    source.addEventListener(kind, (event) => {
      if (kind === "error" && !isServerEvent(event)) {
        // The browser's own error: the connection broke or was refused.
        if (closed) return;
        if (source.readyState === CLOSED) {
          lost();
          return;
        }
        reconnects += 1;
        if (reconnects > MAX_RECONNECTS) lost();
        return;
      }
      if (isServerEvent(event)) onServerEvent(kind, event);
    });
  }

  return stream;
}
