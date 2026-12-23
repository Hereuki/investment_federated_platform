// Ask (web.md 5.3 and section 7): the question box, the agent chip, the time chip, the model
// route line above Send (always visible, before anything is sent) and the suggested
// questions. The other cell's totals (cross-region) arrive with branch 34: this build sends
// `cross_region: null`.

import { useState, type FormEvent, type KeyboardEvent } from "react";
import { Navigate, useNavigate } from "react-router";
import { signInUrl } from "../api/base";
import type { Context, Me, TurnRequest, TurnRequestAgent } from "../api/generated/model";
import { RefusalPanel } from "../components/RefusalPanel";
import { modelRouteView } from "../lib/modelRoute";
import { timeProblem, timeRequest, type TimeChoice } from "../lib/timeChoice";
import { useChosenContext, useContexts, useSuggestions } from "../state/queries";
import { asApiError, useSendTurn } from "../state/sendTurn";
import type { RefusalAction } from "../text/refusals";

export const QUESTION_MAX = 2000;
export const COUNTER_FROM = 1800;

function SuggestedQuestions({ context, onPick }: { context: Context; onPick: (q: string) => void }) {
  const suggestions = useSuggestions(context.context_id);
  const items = suggestions.data?.items ?? [];
  if (items.length === 0) return null;
  return (
    <section className="suggestions" aria-label="Suggested questions">
      <h2>Suggested questions</h2>
      <ul>
        {items.map((s) => (
          <li key={s.id}>
            <button type="button" className="link" onClick={() => onPick(s.question)}>
              {s.question}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function AskForm({ me, context, loading }: { me: Me; context: Context; loading: boolean }) {
  const navigate = useNavigate();
  const [question, setQuestion] = useState("");
  const [agent, setAgent] = useState<string>("automatic");
  const [time, setTime] = useState<TimeChoice>({ mode: "latest" });
  const { send, error, sending, clearError } = useSendTurn();

  // An agent that is not (or no longer) usable here falls back to "Automatic".
  const agentInUse = agent === "automatic" || context.agents.some((a) => a.agent === agent) ? agent : "automatic";
  const route = modelRouteView(context, agentInUse, me.region);
  const problem = timeProblem(time);
  const chosenAgent = context.agents.find((a) => a.agent === agentInUse);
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

  return (
    <form className="ask" onSubmit={onSubmit}>
      <label className="question-box">
        <span>Your question</span>
        <textarea
          value={question}
          maxLength={QUESTION_MAX}
          rows={4}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={onKeyDown}
        />
      </label>
      {question.length >= COUNTER_FROM && (
        <p className="counter" aria-live="polite">
          {question.length} / {QUESTION_MAX}
        </p>
      )}

      <div className="chips">
        <label className="chip">
          <span>Agent</span>
          <select value={agentInUse} onChange={(e) => setAgent(e.target.value)}>
            <option value="automatic">Automatic</option>
            {context.agents.map((a) => (
              <option key={a.agent} value={a.agent}>
                {a.display_name}
              </option>
            ))}
          </select>
        </label>
        <label className="chip">
          <span>Time</span>
          <select
            value={time.mode}
            onChange={(e) =>
              setTime(e.target.value === "latest" ? { mode: "latest" } : { mode: "fixed", asOf: "", knownOn: "" })
            }
          >
            <option value="latest">Latest</option>
            <option value="fixed">Choose dates</option>
          </select>
        </label>
        {time.mode === "fixed" && (
          <span className="dates">
            <label>
              True as of{" "}
              <input type="date" value={time.asOf} onChange={(e) => setTime({ ...time, asOf: e.target.value })} />
            </label>
            <label>
              As known on{" "}
              <input type="date" value={time.knownOn} onChange={(e) => setTime({ ...time, knownOn: e.target.value })} />
            </label>
          </span>
        )}
      </div>
      {chosenAgent && <p className="agent-description">{chosenAgent.description}</p>}
      {problem && time.mode === "fixed" && (
        <output className="problem">{problem}</output>
      )}

      <p className="model-route" data-permitted={route.permitted}>
        {route.line}
      </p>
      <button type="submit" disabled={!canSend}>
        {sending ? "Sending..." : "Send"}
      </button>

      {error && <RefusalPanel code={error.code} message={error.message} auditRef={error.auditRef} onAction={onAction} />}

      <SuggestedQuestions context={context} onPick={setQuestion} />
    </form>
  );
}

export function Ask({ me }: { me: Me }) {
  // Read again whenever the screen opens: the model route must be the current one.
  const contexts = useContexts({ refetchOnMount: "always" });
  const { context } = useChosenContext();

  if (contexts.isPending) return <p>Loading your working contexts...</p>;
  if (contexts.isError) {
    const err = asApiError(contexts.error);
    return (
      <RefusalPanel code={err.code} message={err.message} auditRef={err.auditRef} onAction={() => void contexts.refetch()} />
    );
  }
  if (!context) return <Navigate to="/contexts" replace />;
  return (
    <section>
      <h1>Ask</h1>
      <AskForm key={context.context_id} me={me} context={context} loading={contexts.isFetching} />
    </section>
  );
}
