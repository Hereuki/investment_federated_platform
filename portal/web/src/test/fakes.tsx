// Test doubles: a mocked fetch that answers like the portal, a fake EventSource that behaves
// like the browser's (it keeps the last event id and reconnects by itself), and a helper
// that renders the whole application at an address.

import { QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { App } from "../App";
import type { EventSourceLike } from "../api/turnStream";
import { setEventSourceFactory } from "../api/turnStream";
import { MemoryProvider } from "../state/memory";
import { makeQueryClient } from "../state/queryClient";
import { PortalTheme } from "../theme/PortalTheme";

export interface Call {
  method: string;
  url: string;
  headers: Headers;
  body: unknown;
  credentials: RequestCredentials | undefined;
}

export interface Reply {
  status: number;
  body: unknown;
}

type Route = Reply | ((call: Call, count: number) => Reply);

export const ok = (body: unknown): Reply => ({ status: 200, body });
export const created = (body: unknown): Reply => ({ status: 201, body });
export const fail = (status: number, code: string, message = "A message.", auditRef: string | null = null): Reply => ({
  status,
  body: { error: { code, message, audit_ref: auditRef } },
});

/** Stubs fetch. Keys are "METHOD /path" (the query string is part of the path). */
export function mockApi(routes: Record<string, Route>) {
  const calls: Call[] = [];
  const counts = new Map<string, number>();
  const fetchMock = vi.fn<typeof fetch>(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    const method = (init.method ?? "GET").toUpperCase();
    const headers = new Headers(init.headers);
    const body = typeof init.body === "string" ? JSON.parse(init.body) : null;
    const call: Call = { method, url, headers, body, credentials: init.credentials };
    calls.push(call);
    const key = `${method} ${url}`;
    const n = (counts.get(key) ?? 0) + 1;
    counts.set(key, n);
    const route = routes[key];
    const reply = route === undefined ? fail(404, "not_found") : typeof route === "function" ? route(call, n) : route;
    return new Response(reply.body === null ? null : JSON.stringify(reply.body), {
      status: reply.status,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

type Listener = (event: Event) => void;

export class FakeEventSource implements EventSourceLike {
  static all: FakeEventSource[] = [];
  readyState = 0;
  closed = false;
  lastEventId = "";
  /** The Last-Event-ID the browser would send on each reconnect. */
  reconnects: string[] = [];
  private listeners = new Map<string, Listener[]>();

  constructor(readonly url: string) {
    FakeEventSource.all.push(this);
  }

  static install(): void {
    FakeEventSource.all = [];
    setEventSourceFactory((url) => new FakeEventSource(url));
  }

  static last(): FakeEventSource {
    const source = FakeEventSource.all.at(-1);
    if (!source) throw new Error("no event source was opened");
    return source;
  }

  addEventListener(type: string, listener: Listener): void {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  close(): void {
    this.readyState = 2;
    this.closed = true;
  }

  private dispatch(type: string, event: Event): void {
    for (const l of this.listeners.get(type) ?? []) l(event);
  }

  /** A server event; `id` null sends it without an id line. */
  emit(kind: string, data: unknown, id: number | null = null): void {
    if (this.closed) return;
    this.readyState = 1;
    if (id !== null) this.lastEventId = String(id);
    this.dispatch(kind, new MessageEvent(kind, { data: JSON.stringify(data), lastEventId: this.lastEventId }));
  }

  emitAll(events: { seq: number; kind: string; data: unknown }[]): void {
    for (const e of events) this.emit(e.kind, e.data, e.seq);
  }

  /** The connection breaks; the browser reconnects with Last-Event-ID by itself. */
  drop(): void {
    if (this.closed) return;
    this.readyState = 0;
    this.reconnects.push(this.lastEventId);
    this.dispatch("error", new Event("error"));
  }

  /** The browser gives up (an HTTP error or a wrong content type on reconnect). */
  fail(): void {
    if (this.closed) return;
    this.readyState = 2;
    this.dispatch("error", new Event("error"));
  }
}

export function renderApp(path: string, scheme: "light" | "dark" = "light") {
  const client = makeQueryClient();
  const view = render(
    <PortalTheme scheme={scheme} test>
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[path]}>
          <MemoryProvider>
            <App />
          </MemoryProvider>
        </MemoryRouter>
      </QueryClientProvider>
    </PortalTheme>,
  );
  return { ...view, client };
}

/** What the browser keeps after a test: must stay empty (web.md 4.2). */
export function browserStorage() {
  return { local: window.localStorage.length, session: window.sessionStorage.length };
}
