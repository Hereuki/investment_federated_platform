// Ask (web.md 5.3 and section 7): the question box, the agent chip, the time chip, the model
// route line beside Send (always visible, before anything is sent) and the suggested
// questions. The other cell's totals (cross-region) arrive with branch 34: this build sends
// `cross_region: null`.
//
// Branch 38: one look per agent. The person's agents (those of the context, as before) are a
// list with icon and colour; the chosen one has a card with its description and what it reads,
// its colour on Send, its suggested questions as cards, and the person's recent conversations
// with it (GET /api/v1/conversations of this context). The look comes from the agent's id
// (src/theme/agents.ts); nothing new is asked of the platform.

import { Anchor, Button, NativeSelect, Paper, Text, Textarea, TextInput, Title, UnstyledButton } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router";
import { signInUrl } from "../api/base";
import type { Context, Me, TurnRequest, TurnRequestAgent } from "../api/generated/model";
import { listConversations } from "../api/portal";
import { ModelRouteLine } from "../components/ModelRouteLine";
import { RefusalPanel } from "../components/RefusalPanel";
import { Waiting } from "../components/Waiting";
import { messages, useLang, useT } from "../i18n";
import { formatDate } from "../lib/dates";
import { modelRouteView } from "../lib/modelRoute";
import { timeProblem, timeRequest, type TimeChoice } from "../lib/timeChoice";
import { useMemory } from "../state/memory";
import { useChosenContext, useContexts, useSuggestions } from "../state/queries";
import { asApiError, useSendTurn } from "../state/sendTurn";
import type { RefusalAction } from "../text/refusals";
import { agentLook, agentStyle } from "../theme/agents";
import { AgentIcon, IconChat } from "../theme/icons";

export const QUESTION_MAX = 2000;
export const COUNTER_FROM = 1800;

/** In English; the screen shows them in the language in use (i18n/messages/screens.ts). */
export const AUTOMATIC_DESCRIPTION = messages("en").screens.ask.automaticDescription;
export const RECENT_EMPTY = messages("en").screens.ask.recentEmpty;

/** One entry of the agent list: icon tile, name and short line, pressed when chosen. */
function AgentOption({
  id,
  name,
  chosen,
  onChoose,
}: {
  id: string;
  name: string;
  chosen: boolean;
  onChoose: () => void;
}) {
  const { lang } = useLang();
  const look = agentLook(id, lang);
  return (
    <UnstyledButton
      className="agent-option"
      data-agent={look.id}
      aria-pressed={chosen}
      style={agentStyle(id)}
      onClick={onChoose}
    >
      <span className="agent-tile">
        <AgentIcon agent={look.id} />
      </span>
      <span className="agent-option-text">
        <span className="agent-option-name">{name}</span>
        <span className="agent-option-short">{look.short}</span>
      </span>
    </UnstyledButton>
  );
}

function AgentCard({ id, name, description }: { id: string; name: string; description: string }) {
  const t = useT();
  const { lang } = useLang();
  const look = agentLook(id, lang);
  const automatic = id === "automatic";
  return (
    <section className="agent-card" aria-label={t.screens.ask.chosenAgent}>
      <span className="agent-tile agent-tile-large">
        <AgentIcon agent={look.id} size={30} />
      </span>
      <div className="agent-card-text">
        <Title order={2} className="agent-card-title">
          {automatic ? t.screens.ask.letPlatformChoose : t.screens.ask.askThe(name)}
        </Title>
        <Text className="agent-card-description">{description}</Text>
        <div className="agent-reads">
          <span className="agent-reads-label">{t.screens.ask.reads}</span>
          {look.reads.map((r) => (
            <span key={r} className="agent-read">
              {r}
            </span>
          ))}
        </div>
      </div>
    </section>
  );
}

function SuggestedQuestions({
  context,
  agent,
  onPick,
}: {
  context: Context;
  agent: string;
  onPick: (q: string) => void;
}) {
  const t = useT();
  const suggestions = useSuggestions(context.context_id);
  const all = suggestions.data?.items ?? [];
  // A named agent shows its own suggestions (all of them when it has none); Automatic shows all.
  const own = agent === "automatic" ? all : all.filter((s) => s.agent === agent);
  const items = own.length > 0 ? own : all;
  if (items.length === 0) return null;
  return (
    <section className="suggestions" aria-label={t.screens.ask.suggested}>
      <h2>{t.screens.ask.suggested}</h2>
      <ul className="suggestion-grid">
        {items.map((s) => (
          <li key={s.id}>
            <UnstyledButton className="suggestion" onClick={() => onPick(s.question)}>
              <IconChat size={18} className="suggestion-icon" />
              <span>{s.question}</span>
            </UnstyledButton>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The person's latest conversations with this agent in this context (titles only). */
function RecentWithAgent({ context, agent }: { context: Context; agent: string }) {
  const t = useT();
  const { lang } = useLang();
  const query = useQuery({
    queryKey: ["conversations", false, context.context_id],
    queryFn: () => listConversations(false, context.context_id),
    staleTime: 0,
    gcTime: 0,
  });
  const items = (query.data?.items ?? []).filter((c) => agent === "automatic" || c.agent === agent).slice(0, 3);
  return (
    <Paper withBorder radius="lg" p="md" component="section" aria-label={t.screens.ask.recent} className="side-card">
      <h2 className="side-title">{t.screens.ask.recent}</h2>
      {query.isPending && <Text size="sm" c="dimmed">{t.screens.common.loading}</Text>}
      {!query.isPending && items.length === 0 && (
        <Text size="sm" c="dimmed">
          {t.screens.ask.recentEmpty}
        </Text>
      )}
      {items.length > 0 && (
        <ul className="recent-list">
          {items.map((c) => (
            <li key={c.conversation_id}>
              <Link className="recent-item" to={`/c/${encodeURIComponent(c.conversation_id)}`}>
                <span className="recent-title">{c.title}</span>
                <span className="recent-when">{formatDate(c.last_turn_at, lang)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      <Anchor component={Link} to="/history" size="sm">
        {t.screens.ask.seeEvery}
      </Anchor>
    </Paper>
  );
}

function AskForm({ me, context, loading }: { me: Me; context: Context; loading: boolean }) {
  const navigate = useNavigate();
  const t = useT();
  const { lang } = useLang();
  const { askDraft, setAskDraft } = useMemory();
  // A draft from "Ask the <agent> about it" fills the box once; it is never sent by itself.
  const [question, setQuestion] = useState(() => askDraft?.question ?? "");
  const [agent, setAgent] = useState<string>(() => askDraft?.agent ?? "automatic");
  const [time, setTime] = useState<TimeChoice>({ mode: "latest" });
  const { send, error, sending, clearError } = useSendTurn();
  useEffect(() => {
    if (askDraft) setAskDraft(null);
  }, [askDraft, setAskDraft]);

  // An agent that is not (or no longer) usable here falls back to "Automatic".
  const agentInUse = agent === "automatic" || context.agents.some((a) => a.agent === agent) ? agent : "automatic";
  const route = modelRouteView(context, agentInUse, me.region, lang);
  const problem = timeProblem(time, undefined, lang);
  const chosenAgent = context.agents.find((a) => a.agent === agentInUse);
  const look = agentLook(agentInUse, lang);
  const canSend = question.trim().length > 0 && route.permitted && problem === null && !sending && !loading;

  const request = (buildIfMissing: boolean): TurnRequest => ({
    question: question.trim(),
    context_id: context.context_id,
    conversation_id: null,
    agent: agentInUse as TurnRequestAgent,
    time: timeRequest(time),
    shown_model_routes: route.routes,
    build_if_missing: buildIfMissing,
    cross_region: null,
  });

  const submit = (buildIfMissing = false) => {
    if (!canSend) return;
    void send(request(buildIfMissing));
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    submit();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  };

  const onAction = (action: RefusalAction) => {
    if (action === "choose_context") navigate("/contexts");
    else if (action === "build_one") submit(true);
    else if (action === "try_again" || action === "ask_again") submit();
    else if (action === "new_question") {
      clearError();
      setQuestion("");
    } else if (action === "sign_in_again") window.location.assign(signInUrl("/ask", true));
    else if (action === "sign_in") navigate("/signin?next=%2Fask");
  };

  const agentOptions = [
    { value: "automatic", label: t.screens.ask.automatic },
    ...context.agents.map((a) => ({ value: a.agent, label: a.display_name })),
  ];

  return (
    <div className="ask-layout" data-agent={look.id} style={agentStyle(agentInUse)}>
      <aside className="agent-list" aria-label={t.screens.ask.agents}>
        <p className="agent-list-title">{t.screens.ask.agents}</p>
        {agentOptions.map((o) => (
          <AgentOption
            key={o.value}
            id={o.value}
            name={o.label}
            chosen={agentInUse === o.value}
            onChoose={() => setAgent(o.value)}
          />
        ))}
      </aside>

      <div className="ask-main">
        <AgentCard
          id={agentInUse}
          name={chosenAgent?.display_name ?? t.screens.ask.automatic}
          description={chosenAgent?.description ?? t.screens.ask.automaticDescription}
        />

        <Paper component="form" withBorder radius="lg" className="ask" onSubmit={onSubmit}>
          <Textarea
            label={t.screens.common.yourQuestion}
            value={question}
            maxLength={QUESTION_MAX}
            rows={4}
            placeholder={look.placeholder}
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

          <div className="ask-controls">
            <NativeSelect
              label={t.screens.ask.agent}
              value={agentInUse}
              data={agentOptions}
              onChange={(e) => setAgent(e.currentTarget.value)}
              className="chip"
              size="sm"
            />
            <NativeSelect
              label={t.screens.time.label}
              value={time.mode}
              data={[
                { value: "latest", label: t.screens.time.latest },
                { value: "fixed", label: t.screens.time.chooseDates },
              ]}
              onChange={(e) =>
                setTime(
                  e.currentTarget.value === "latest" ? { mode: "latest" } : { mode: "fixed", asOf: "", knownOn: "" },
                )
              }
              className="chip"
              size="sm"
            />
            {time.mode === "fixed" && (
              <>
                <TextInput
                  type="date"
                  label={t.screens.time.trueAsOf}
                  size="sm"
                  value={time.asOf}
                  onChange={(e) => setTime({ ...time, asOf: e.currentTarget.value })}
                />
                <TextInput
                  type="date"
                  label={t.screens.time.asKnownOn}
                  size="sm"
                  value={time.knownOn}
                  onChange={(e) => setTime({ ...time, knownOn: e.currentTarget.value })}
                />
              </>
            )}
          </div>
          {problem && time.mode === "fixed" && <output className="problem">{problem}</output>}

          <div className="send-row">
            <ModelRouteLine route={route} />
            <Button type="submit" color={look.colour} size="md" disabled={!canSend} className="send">
              {sending ? t.screens.common.sending : t.screens.common.send}
            </Button>
          </div>

          {error && (
            <RefusalPanel code={error.code} message={error.message} auditRef={error.auditRef} onAction={onAction} />
          )}
        </Paper>

        <SuggestedQuestions context={context} agent={agentInUse} onPick={setQuestion} />
      </div>

      <div className="ask-side">
        <RecentWithAgent context={context} agent={agentInUse} />
        <Paper withBorder radius="lg" p="md" component="section" aria-label={t.screens.ask.howAnswersWork} className="side-card">
          <h2 className="side-title">{t.screens.ask.howAnswersWork}</h2>
          <Text size="sm" c="dimmed" lh={1.55}>
            {t.screens.ask.howAnswersWorkText}
          </Text>
        </Paper>
      </div>
    </div>
  );
}

export function Ask({ me }: { me: Me }) {
  // Read again whenever the screen opens: the model route must be the current one.
  const t = useT();
  const contexts = useContexts({ refetchOnMount: "always" });
  const { context } = useChosenContext();

  if (contexts.isPending) return <Waiting text={t.screens.common.loadingContexts} />;
  if (contexts.isError) {
    const err = asApiError(contexts.error);
    return (
      <RefusalPanel code={err.code} message={err.message} auditRef={err.auditRef} onAction={() => void contexts.refetch()} />
    );
  }
  if (!context) return <Navigate to="/contexts" replace />;
  return (
    <section className="ask-page">
      <h1 className="visually-hidden">{t.screens.ask.heading}</h1>
      <AskForm key={context.context_id} me={me} context={context} loading={contexts.isFetching} />
    </section>
  );
}
