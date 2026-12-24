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
import { RefusalPanel } from "../components/RefusalPanel";
import { Waiting } from "../components/Waiting";
import { formatDate } from "../lib/dates";
import { modelRouteView, type ModelRouteView } from "../lib/modelRoute";
import { timeProblem, timeRequest, type TimeChoice } from "../lib/timeChoice";
import { useMemory } from "../state/memory";
import { useChosenContext, useContexts, useSuggestions } from "../state/queries";
import { asApiError, useSendTurn } from "../state/sendTurn";
import type { RefusalAction } from "../text/refusals";
import { agentLook, agentStyle } from "../theme/agents";
import { AgentIcon, IconBlock, IconChat, IconCloud, IconLock } from "../theme/icons";

export const QUESTION_MAX = 2000;
export const COUNTER_FROM = 1800;

export const AUTOMATIC_DESCRIPTION =
  "The platform reads your question and hands it to the agent of your role that fits it best.";
export const RECENT_EMPTY = "No conversation with this agent here yet.";

/** The model route line (web.md 7) with an icon for where the question goes. */
export function ModelRouteLine({ route }: { route: ModelRouteView }) {
  const where = !route.permitted ? "none" : route.routes.includes("hosted") ? "hosted" : "local";
  return (
    <p className="model-route" data-permitted={route.permitted} data-where={where}>
      {where === "none" ? <IconBlock size={16} /> : where === "hosted" ? <IconCloud size={16} /> : <IconLock size={16} />}
      {route.line}
    </p>
  );
}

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
  const look = agentLook(id);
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
  const look = agentLook(id);
  const automatic = id === "automatic";
  return (
    <section className="agent-card" aria-label="Chosen agent">
      <span className="agent-tile agent-tile-large">
        <AgentIcon agent={look.id} size={30} />
      </span>
      <div className="agent-card-text">
        <Title order={2} className="agent-card-title">
          {automatic ? "Let the platform choose the agent" : `Ask the ${name}`}
        </Title>
        <Text className="agent-card-description">{description}</Text>
        <div className="agent-reads">
          <span className="agent-reads-label">Reads</span>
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
  const suggestions = useSuggestions(context.context_id);
  const all = suggestions.data?.items ?? [];
  // A named agent shows its own suggestions (all of them when it has none); Automatic shows all.
  const own = agent === "automatic" ? all : all.filter((s) => s.agent === agent);
  const items = own.length > 0 ? own : all;
  if (items.length === 0) return null;
  return (
    <section className="suggestions" aria-label="Suggested questions">
      <h2>Suggested questions</h2>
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
  const query = useQuery({
    queryKey: ["conversations", false, context.context_id],
    queryFn: () => listConversations(false, context.context_id),
    staleTime: 0,
    gcTime: 0,
  });
  const items = (query.data?.items ?? []).filter((c) => agent === "automatic" || c.agent === agent).slice(0, 3);
  return (
    <Paper withBorder radius="lg" p="md" component="section" aria-label="Recent with this agent" className="side-card">
      <h2 className="side-title">Recent with this agent</h2>
      {query.isPending && <Text size="sm" c="dimmed">Loading...</Text>}
      {!query.isPending && items.length === 0 && (
        <Text size="sm" c="dimmed">
          {RECENT_EMPTY}
        </Text>
      )}
      {items.length > 0 && (
        <ul className="recent-list">
          {items.map((c) => (
            <li key={c.conversation_id}>
              <Link className="recent-item" to={`/c/${encodeURIComponent(c.conversation_id)}`}>
                <span className="recent-title">{c.title}</span>
                <span className="recent-when">{formatDate(c.last_turn_at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      <Anchor component={Link} to="/history" size="sm">
        See every conversation
      </Anchor>
    </Paper>
  );
}

function AskForm({ me, context, loading }: { me: Me; context: Context; loading: boolean }) {
  const navigate = useNavigate();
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
  const route = modelRouteView(context, agentInUse, me.region);
  const problem = timeProblem(time);
  const chosenAgent = context.agents.find((a) => a.agent === agentInUse);
  const look = agentLook(agentInUse);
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
    { value: "automatic", label: "Automatic" },
    ...context.agents.map((a) => ({ value: a.agent, label: a.display_name })),
  ];

  return (
    <div className="ask-layout" data-agent={look.id} style={agentStyle(agentInUse)}>
      <aside className="agent-list" aria-label="Agents">
        <p className="agent-list-title">Agents</p>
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
          name={chosenAgent?.display_name ?? "Automatic"}
          description={chosenAgent?.description ?? AUTOMATIC_DESCRIPTION}
        />

        <Paper component="form" withBorder radius="lg" className="ask" onSubmit={onSubmit}>
          <Textarea
            label="Your question"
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
              label="Agent"
              value={agentInUse}
              data={agentOptions}
              onChange={(e) => setAgent(e.currentTarget.value)}
              className="chip"
              size="sm"
            />
            <NativeSelect
              label="Time"
              value={time.mode}
              data={[
                { value: "latest", label: "Latest" },
                { value: "fixed", label: "Choose dates" },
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
                  label="True as of"
                  size="sm"
                  value={time.asOf}
                  onChange={(e) => setTime({ ...time, asOf: e.currentTarget.value })}
                />
                <TextInput
                  type="date"
                  label="As known on"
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
              {sending ? "Sending..." : "Send"}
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
        <Paper withBorder radius="lg" p="md" component="section" aria-label="How answers work" className="side-card">
          <h2 className="side-title">How answers work</h2>
          <Text size="sm" c="dimmed" lh={1.55}>
            Each answer lists its facts, draws them as a graph, says what was left out of your view and ends with a
            receipt you can check.
          </Text>
        </Paper>
      </div>
    </div>
  );
}

export function Ask({ me }: { me: Me }) {
  // Read again whenever the screen opens: the model route must be the current one.
  const contexts = useContexts({ refetchOnMount: "always" });
  const { context } = useChosenContext();

  if (contexts.isPending) return <Waiting text="Loading your working contexts..." />;
  if (contexts.isError) {
    const err = asApiError(contexts.error);
    return (
      <RefusalPanel code={err.code} message={err.message} auditRef={err.auditRef} onAction={() => void contexts.refetch()} />
    );
  }
  if (!context) return <Navigate to="/contexts" replace />;
  return (
    <section className="ask-page">
      <h1 className="visually-hidden">Ask</h1>
      <AskForm key={context.context_id} me={me} context={context} loading={contexts.isFetching} />
    </section>
  );
}
