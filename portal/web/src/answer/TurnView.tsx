// One turn of a conversation (web.md 5.4).
//
// While it runs: the progress line only, replaced by each new status. Evidence, text,
// citations, withheld and receipt are collected and drawn when `done` arrives, and only if
// both the text and the receipt exist (fix A3); otherwise the turn is read with
// GET /api/v1/turns/{turn_id}. A refusal takes the place of the answer.
//
// A finished turn is read with GET /api/v1/turns/{turn_id} and drawn by content_state.
//
// Branch 38: every turn is a card in its agent's look (TurnCard): the agent chip in its head, a
// spinner, the progress line and placeholder lines while it runs, the refusal notice or the answer.

import { Button, Loader, Skeleton, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { trustedEventsUrl, signInUrl } from "../api/base";
import {
  readAnswer,
  readCitation,
  readEvidenceItem,
  readReceipt,
  readRefusal,
  readWithheld,
  type Citation,
  type EvidenceItem,
  type FiledAnswer,
  type Receipt,
  type Refusal,
  type Withheld,
} from "../api/content";
import type { Context, Route } from "../api/generated/model";
import { ApiError } from "../api/http";
import { cancelTurn, readTurn } from "../api/portal";
import { openTurnStream } from "../api/turnStream";
import { RefusalPanel } from "../components/RefusalPanel";
import { messages, useLang, type Lang } from "../i18n";
import { en } from "../i18n/messages/answer";
import { modelRouteView } from "../lib/modelRoute";
import { ModelRouteLine } from "../components/ModelRouteLine";
import { useMemory, type SentQuestion } from "../state/memory";
import { useContexts, useMe } from "../state/queries";
import { asApiError, useSendTurn } from "../state/sendTurn";
import type { RefusalAction } from "../text/refusals";
import { progressLine, routeChip, routeReason } from "../text/status";
import { AnswerView } from "./AnswerView";
import { TurnActions } from "./TurnActions";
import { TurnCard } from "./TurnCard";

export const RUNNING_STATUSES: ReadonlySet<string> = new Set(["received", "running", "filing"]);

/** A turn's status in words, in the interface language (English by default); an unknown status as sent. */
export function statusWords(status: string, lang: Lang = "en"): string {
  return messages(lang).answer.turn.status[status] ?? status;
}

export const RESTRICTED_SINCE = en.turn.restrictedSince;
export const ERASED = en.turn.erased;
export const NO_LONGER_ENTITLED = en.turn.noLongerEntitled;
export const NO_RECEIPT = en.turn.noReceipt;
export const CONNECTION_LOST = en.turn.connectionLost;

// ---------------------------------------------------------------------------------------
// Actions of a refusal and "change" on the agent chip: a new turn, from the question still
// in memory. Without it, "Ask again" and "Build one" open /ask.
// ---------------------------------------------------------------------------------------

function useTurnActions(sent: SentQuestion | undefined) {
  const navigate = useNavigate();
  const location = useLocation();
  const { send, error, sending } = useSendTurn();

  const onAction = (action: RefusalAction) => {
    switch (action) {
      case "choose_context":
        navigate("/contexts");
        return;
      case "new_question":
        navigate("/ask");
        return;
      case "sign_in_again":
        window.location.assign(signInUrl(location.pathname, true));
        return;
      case "sign_in":
        navigate(`/signin?next=${encodeURIComponent(location.pathname)}`);
        return;
      case "build_one":
        if (sent) void send({ ...sent.request, conversation_id: null, build_if_missing: true });
        else navigate("/ask");
        return;
      case "ask_again":
      case "try_again":
        if (sent) void send({ ...sent.request, conversation_id: null });
        else navigate("/ask");
        return;
      case "reload_contexts":
        return;
    }
  };
  return { onAction, send, sendError: error, sending };
}

/**
 * "Ask the <agent> about it" (the Graph tab, branch 38): the conversation's context is chosen, the
 * agent and a question about the entity go into the Ask screen's box (memory only), Ask opens.
 */
function useAskAbout(context: Context | null) {
  const navigate = useNavigate();
  const { chooseContext, setAskDraft } = useMemory();
  if (!context) return undefined;
  return (agent: string, question: string) => {
    chooseContext(context.context_id);
    setAskDraft({ agent, question });
    navigate("/ask");
  };
}

// ---------------------------------------------------------------------------------------
// The agent chip of a turn, with "change"
// ---------------------------------------------------------------------------------------

interface Alternative {
  agent: string;
  display_name: string;
}

function alternatives(route: Route, context: Context | null): Alternative[] {
  const out: Alternative[] = [];
  for (const a of route.alternatives) {
    const agent = typeof a === "string" ? a : typeof (a as Alternative)?.agent === "string" ? (a as Alternative).agent : null;
    if (!agent || agent === route.agent) continue;
    const named = typeof a === "object" && a !== null && typeof (a as Alternative).display_name === "string";
    const display =
      (named ? (a as Alternative).display_name : null) ??
      context?.agents.find((x) => x.agent === agent)?.display_name ??
      agent;
    out.push({ agent, display_name: display });
  }
  return out;
}

function AgentChip({
  route,
  turnId,
  sent,
  running,
}: {
  route: Route;
  turnId: string;
  sent: SentQuestion | undefined;
  running: boolean;
}) {
  const { lang } = useLang();
  const t = messages(lang).answer.turn;
  const [open, setOpen] = useState(false);
  const me = useMe().data;
  const contexts = useContexts().data?.items ?? [];
  const context = sent ? (contexts.find((c) => c.context_id === sent.request.context_id) ?? null) : null;
  const { send, sendError, sending, onAction } = useTurnActions(sent);
  const options = alternatives(route, context);
  // "change" needs the question in memory and a context to show each model route from.
  const canChange = sent !== undefined && context !== null && options.length > 0;

  const change = async (agent: string, routes: ("local" | "hosted")[]) => {
    if (!sent) return;
    if (running) {
      try {
        await cancelTurn(turnId);
      } catch {
        // a turn that has finished in the meantime cannot be cancelled; the new one is sent anyway
      }
    }
    await send({ ...sent.request, agent: agent as typeof sent.request.agent, conversation_id: null, shown_model_routes: routes });
  };

  return (
    <div className="agent-chip-line">
      <span className="chip">{routeChip(route.display_name, route.routed, lang)}</span>{" "}
      <span className="reason">{routeReason(route.reason_code, lang)}</span>{" "}
      {canChange && (
        <button type="button" className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
          {t.change}
        </button>
      )}
      {open && context && me && (
        <ul className="alternatives">
          {options.map((o) => {
            const view = modelRouteView(context, o.agent, me.region, lang);
            return (
              <li key={o.agent}>
                <ModelRouteLine route={view} />
                <Button
                  size="xs"
                  variant="default"
                  disabled={!view.permitted || sending}
                  onClick={() => void change(o.agent, view.routes)}
                >
                  {t.askInstead(o.display_name)}
                </Button>
              </li>
            );
          })}
        </ul>
      )}
      {sendError && (
        <RefusalPanel code={sendError.code} message={sendError.message} auditRef={sendError.auditRef} onAction={onAction} />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------------------
// A running turn
// ---------------------------------------------------------------------------------------

interface Collected {
  evidence: EvidenceItem[];
  text: string | null;
  citations: Citation[];
  withheld: Withheld | null;
  receipt: Receipt | null;
  error: Refusal | null;
}

type Outcome = { kind: "filed"; filed: FiledAnswer } | { kind: "refused"; refusal: Refusal };

function LiveTurn({
  turnId,
  sent,
  onRead,
  onFinished,
  context,
}: {
  turnId: string;
  sent: SentQuestion | undefined;
  onRead: () => void;
  onFinished?: () => void;
  context: Context | null;
}) {
  const { lang } = useLang();
  const t = messages(lang).answer.turn;
  // The last status that has a progress line, drawn in the language in use.
  const [progress, setProgress] = useState<{ code: unknown; detail: unknown } | null>(null);
  const [route, setRoute] = useState<Route | null>(sent?.created.route ?? null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [lost, setLost] = useState(false);
  const [cancelError, setCancelError] = useState<ApiError | null>(null);
  const collected = useRef<Collected | null>(null);
  // Kept in a ref so that a new callback of the parent never reopens the stream.
  const finished = useRef(onFinished);
  useEffect(() => {
    finished.current = onFinished;
  }, [onFinished]);
  const eventsUrl = trustedEventsUrl(sent?.created.events_url, turnId);
  const question = sent?.request.question ?? null;
  const { onAction } = useTurnActions(sent);
  const askAbout = useAskAbout(context);

  useEffect(() => {
    const c: Collected = { evidence: [], text: null, citations: [], withheld: null, receipt: null, error: null };
    collected.current = c;
    const stream = openTurnStream(eventsUrl, {
      onEvent: ({ kind, data }) => {
        switch (kind) {
          case "status": {
            if (progressLine(data.code, data.detail)) setProgress({ code: data.code, detail: data.detail });
            return;
          }
          case "route":
            if (typeof data.display_name === "string") setRoute(data as unknown as Route);
            return;
          case "evidence": {
            const item = readEvidenceItem(data);
            if (item) c.evidence.push(item);
            return;
          }
          case "text":
            if (typeof data.text === "string") c.text = data.text;
            return;
          case "citation": {
            const citation = readCitation(data);
            if (citation) c.citations.push(citation);
            return;
          }
          case "withheld":
            c.withheld = readWithheld(data);
            return;
          case "receipt":
            c.receipt = readReceipt(data);
            return;
          case "error":
            c.error = readRefusal(data);
            return;
          case "done":
            finished.current?.();
            if (c.error) {
              setOutcome({ kind: "refused", refusal: c.error });
            } else if (data.status === "answered" && c.text !== null && c.receipt !== null) {
              setOutcome({
                kind: "filed",
                filed: {
                  question,
                  answer: { text: c.text, citations: c.citations },
                  evidence: c.evidence,
                  withheld: c.withheld,
                  receipt: c.receipt,
                },
              });
            } else {
              onRead(); // the events are gone or incomplete: read the stored turn
            }
            return;
        }
      },
      onLost: () => setLost(true),
    });
    return () => stream.close();
  }, [eventsUrl, question, onRead]);

  const cancel = async () => {
    setCancelError(null);
    try {
      await cancelTurn(turnId);
    } catch (e) {
      const err = asApiError(e);
      if (err.code !== "turn_finished") setCancelError(err);
    }
  };

  const running = outcome === null && !lost;
  const agent = route?.agent ?? sent?.request.agent ?? null;
  const chip = route ? <AgentChip route={route} turnId={turnId} sent={sent} running={running} /> : undefined;
  return (
    <div className="turn">
      {outcome?.kind !== "filed" && question !== null && <p className="question">{question}</p>}
      {running && (
        <TurnCard agent={agent} head={chip ?? <Text fw={600}>{t.onItsWay}</Text>} className="turn-running">
          <div className="progress">
            <Loader size="sm" aria-hidden="true" />
            <p aria-live="polite">{(progress && progressLine(progress.code, progress.detail, lang)) ?? t.sending}</p>
            <Button variant="default" size="xs" onClick={() => void cancel()}>
              {t.cancel}
            </Button>
          </div>
          <div className="answer-placeholder" aria-hidden="true">
            <Skeleton height={12} radius="xl" />
            <Skeleton height={12} radius="xl" width="92%" />
            <Skeleton height={12} radius="xl" width="64%" />
          </div>
        </TurnCard>
      )}
      {lost && outcome === null && (
        <TurnCard agent={agent} head={chip}>
          <div className="refusal" role="alert">
            <div className="refusal-body">
              <p className="refusal-sentence">{t.connectionLost}</p>
              <Button size="xs" variant="default" onClick={onRead}>
                {t.reload}
              </Button>
            </div>
          </div>
        </TurnCard>
      )}
      {cancelError && <RefusalPanel code={cancelError.code} message={cancelError.message} auditRef={cancelError.auditRef} />}
      {outcome?.kind === "filed" && (
        <AnswerView
          filed={outcome.filed}
          idPrefix={turnId}
          agent={agent}
          head={chip}
          context={context}
          onAskAbout={askAbout}
          footer={<TurnActions turnId={turnId} />}
        />
      )}
      {outcome?.kind === "refused" && (
        <TurnCard agent={agent} head={chip}>
          <RefusalPanel
            code={outcome.refusal.code}
            message={outcome.refusal.message}
            auditRef={outcome.refusal.audit_ref}
            onAction={onAction}
            allow={(a) => a !== "build_one" || outcome.refusal.can_build}
          />
        </TurnCard>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------------------
// A stored turn
// ---------------------------------------------------------------------------------------

function ReadTurn({
  turnId,
  sent,
  onPending,
  context,
}: {
  turnId: string;
  sent: SentQuestion | undefined;
  onPending: () => void;
  context: Context | null;
}) {
  const query = useQuery({
    queryKey: ["turn", turnId],
    queryFn: () => readTurn(turnId),
    gcTime: 0,
    staleTime: 0,
  });
  const { lang } = useLang();
  const t = messages(lang).answer.turn;
  const { onAction } = useTurnActions(sent);
  const askAbout = useAskAbout(context);
  const contentState = query.data?.turn.content_state;

  useEffect(() => {
    if (contentState === "pending") onPending();
  }, [contentState, onPending]);

  if (query.isPending) {
    return (
      <div className="turn">
        <TurnCard agent={sent?.request.agent ?? null} head={<Text fw={600}>{t.opening}</Text>}>
          <div className="answer-placeholder" aria-hidden="true">
            <Skeleton height={12} radius="xl" />
            <Skeleton height={12} radius="xl" width="80%" />
          </div>
        </TurnCard>
      </div>
    );
  }
  if (query.isError) {
    const err = asApiError(query.error);
    return (
      <div className="turn">
        <RefusalPanel
          code={err.code}
          message={err.message}
          auditRef={err.auditRef}
          sentence={err.code === "not_entitled" ? t.noLongerEntitled : undefined}
          onAction={err.code === "not_entitled" ? undefined : onAction}
        />
      </div>
    );
  }

  const turn = query.data.turn;
  const agent = turn.route && typeof turn.route.agent === "string" ? turn.route.agent : null;
  const chip = turn.route && typeof turn.route.display_name === "string" && (
    <AgentChip route={turn.route} turnId={turnId} sent={sent} running={false} />
  );

  switch (turn.content_state) {
    case "shown": {
      const answer = readAnswer(turn.answer);
      const receipt = readReceipt(turn.receipt);
      if (!answer || !receipt) {
        return (
          <div className="turn">
            {turn.question !== null && <p className="question">{turn.question}</p>}
            <TurnCard agent={agent} head={chip || undefined}>
              <p className="refusal notice-plain">{t.noReceipt}</p>
            </TurnCard>
          </div>
        );
      }
      const filed: FiledAnswer = {
        question: turn.question,
        answer,
        evidence: turn.evidence.map(readEvidenceItem).filter((e): e is EvidenceItem => e !== null),
        withheld: readWithheld(turn.withheld),
        receipt,
      };
      return (
        <div className="turn">
          <AnswerView
            filed={filed}
            idPrefix={turnId}
            agent={agent}
            head={chip || undefined}
            context={context}
            onAskAbout={askAbout}
            footer={<TurnActions turnId={turnId} pinned={query.data.pinned} feedback={query.data.feedback} />}
          />
        </div>
      );
    }
    case "pending":
      return (
        <div className="turn">
          <TurnCard agent={agent} head={chip || undefined}>
            <div className="progress">
              <Loader size="sm" aria-hidden="true" />
              <p>{t.beingAnswered}</p>
            </div>
          </TurnCard>
        </div>
      );
    case "restricted_since":
      return (
        <div className="turn">
          {turn.question !== null && <p className="question">{turn.question}</p>}
          <TurnCard agent={agent} head={chip || undefined}>
            <p className="notice">{t.restrictedSince}</p>
          </TurnCard>
        </div>
      );
    case "erased":
      return (
        <div className="turn">
          <TurnCard agent={agent}>
            <p className="notice">{t.erased}</p>
          </TurnCard>
        </div>
      );
    default: {
      const refusal = readRefusal(turn.refusal);
      return (
        <div className="turn">
          {turn.question !== null && <p className="question">{turn.question}</p>}
          <TurnCard agent={agent} head={chip || undefined}>
            <p className="status-words">{statusWords(turn.status, lang)}</p>
            {refusal && (
              <RefusalPanel
                code={refusal.code}
                message={refusal.message}
                auditRef={refusal.audit_ref}
                onAction={onAction}
                allow={(a) => a !== "build_one" || refusal.can_build}
              />
            )}
          </TurnCard>
        </div>
      );
    }
  }
}

// ---------------------------------------------------------------------------------------

export function TurnView({
  turnId,
  pointerStatus,
  onFinished,
  context = null,
}: {
  turnId: string;
  pointerStatus: string;
  /** Called when the stream of a running turn reaches `done` (the conversation is read again). */
  onFinished?: () => void;
  /** The conversation's context (the Graph tab's "Ask the <agent> about it"). */
  context?: Context | null;
}) {
  const { sentQuestion } = useMemory();
  const sent = sentQuestion(turnId);
  const [mode, setMode] = useState<"live" | "read">(RUNNING_STATUSES.has(pointerStatus) ? "live" : "read");
  // live -> read -> live at most twice, so a stream that ends while the stored turn still
  // says "pending" cannot loop.
  const switches = useRef(0);

  const toRead = useCallback(() => setMode("read"), []);
  const toLive = useCallback(() => {
    if (switches.current >= 2) return;
    switches.current += 1;
    setMode("live");
  }, []);

  return mode === "live" ? (
    <LiveTurn turnId={turnId} sent={sent} onRead={toRead} onFinished={onFinished} context={context} />
  ) : (
    <ReadTurn turnId={turnId} sent={sent} onPending={toLive} context={context} />
  );
}
