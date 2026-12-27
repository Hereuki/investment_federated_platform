// The follow-up box of a conversation (web.md 5.4): the same question box as Ask, without the
// agent and time chips, because a conversation keeps its context, agent and time pair. The
// model route line stands above it (web.md 7) and is the conversation's agent's route. It
// sends POST /api/v1/turns with this conversation's id, its agent and its time pair; the
// earlier turns are not sent: ask-service rebuilds them from the audit store under today's
// rules and gives them to the language model gateway (fix A5). Disabled while a turn runs.
// Branch 38: a card in the conversation's agent's look, Send in its colour.

import { Button, Paper, Textarea } from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type KeyboardEvent } from "react";
import { useNavigate } from "react-router";
import type { ConversationDetail, Context, Me, TimeFixed, TimeLatest, TurnRequest, TurnRequestAgent } from "../api/generated/model";
import { ModelRouteLine } from "../components/ModelRouteLine";
import { RefusalPanel } from "../components/RefusalPanel";
import { messages, useLang, useT } from "../i18n";
import { modelRouteView } from "../lib/modelRoute";
import { useSendTurn } from "../state/sendTurn";
import { modelRouteLinesFor } from "../text/modelRoute";
import type { RefusalAction } from "../text/refusals";
import { agentLook, agentStyle } from "../theme/agents";
import { COUNTER_FROM, QUESTION_MAX } from "./Ask";

/** In English; the box shows it in the language in use (i18n/messages/screens.ts). */
export const FOLLOW_UP_BUSY = messages("en").screens.followUp.busy;

/** The conversation's time pair as a request's `time`. */
export function conversationTime(time: Record<string, unknown>): TimeLatest | TimeFixed {
  if (time.mode === "fixed" && typeof time.as_of === "string" && typeof time.known_at === "string") {
    return { mode: "fixed", as_of: time.as_of, known_at: time.known_at };
  }
  return { mode: "latest" };
}

export function FollowUp({
  me,
  conversation,
  context,
  running,
}: {
  me: Me;
  conversation: ConversationDetail;
  context: Context | null;
  running: boolean;
}) {
  const navigate = useNavigate();
  const t = useT();
  const { lang } = useLang();
  const queryClient = useQueryClient();
  const [question, setQuestion] = useState("");
  const { send, error, sending, clearError } = useSendTurn();
  const route = context
    ? modelRouteView(context, conversation.agent, me.region, lang)
    : { line: modelRouteLinesFor(lang).none(), routes: [], permitted: false };
  const canSend = question.trim().length > 0 && route.permitted && !running && !sending;

  const request = (): TurnRequest => ({
    question: question.trim(),
    context_id: conversation.context_id,
    conversation_id: conversation.conversation_id,
    agent: conversation.agent as TurnRequestAgent,
    time: conversationTime(conversation.time),
    shown_model_routes: route.routes,
    build_if_missing: false,
    cross_region: null,
  });

  const submit = async () => {
    if (!canSend) return;
    if (await send(request())) {
      setQuestion("");
      void queryClient.invalidateQueries({ queryKey: ["conversation", conversation.conversation_id] });
    }
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void submit();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  };

  const onAction = (action: RefusalAction) => {
    if (action === "new_question" || action === "choose_context") navigate("/ask");
    else if (action === "try_again" || action === "ask_again") void submit();
    else if (action === "sign_in") navigate(`/signin?next=${encodeURIComponent(`/c/${conversation.conversation_id}`)}`);
    else clearError();
  };

  const look = agentLook(conversation.agent, lang);
  return (
    <Paper
      component="form"
      withBorder
      radius="lg"
      className="follow-up"
      onSubmit={onSubmit}
      aria-label={t.screens.followUp.form}
      style={agentStyle(conversation.agent)}
    >
      <Textarea
        label={t.screens.followUp.label}
        value={question}
        maxLength={QUESTION_MAX}
        rows={2}
        disabled={running}
        placeholder={t.screens.followUp.placeholder}
        onChange={(e) => setQuestion(e.currentTarget.value)}
        onKeyDown={onKeyDown}
        classNames={{ label: "question-label" }}
        className="question-box"
      />
      {question.length >= COUNTER_FROM && (
        <p className="counter" aria-live="polite">
          {question.length} / {QUESTION_MAX}
        </p>
      )}
      {running && <p className="follow-up-busy">{t.screens.followUp.busy}</p>}
      <div className="send-row">
        <ModelRouteLine route={route} />
        <Button type="submit" color={look.colour} disabled={!canSend} className="send">
          {sending ? t.screens.common.sending : t.screens.common.send}
        </Button>
      </div>
      {error && <RefusalPanel code={error.code} message={error.message} auditRef={error.auditRef} onAction={onAction} />}
    </Paper>
  );
}
