// The demo screens: sign-in, then one screen to pick the working context and agent, ask, watch
// the progress and read the answer (docs/contracts/api/web.md, 5.1, 5.3, 5.4; demo depth).

import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { AnswerView } from "./Answer";
import type { CellInfo } from "./cell";
import { ApiError, createTurn, getContexts, getMe, readTurn, signOut } from "./api/client";
import type { CreatedTurn, Me, WorkingContext } from "./api/client";
import { emptyTurn, openTurnStream } from "./api/turnStream";
import type { TurnView } from "./api/turnStream";

const SIGN_IN_ERRORS: Record<string, string> = {
  sign_in_expired: "Signing in took too long. Start again.",
  sign_in_failed: "Sign-in did not succeed. Start again.",
  sign_in_not_configured: "This portal is not registered with the sign-in service. Tell the administrator.",
  identity_unavailable: "The sign-in service cannot be reached. Try again in a moment.",
};

const REFUSALS: Record<string, string> = {
  not_entitled: "You do not hold this working context.",
  policy_denied: "Your role may not use this agent here.",
  model_route_not_shown: "The model route changed. Check it and send again.",
  ask_service_unavailable: "The question service cannot be reached. Try again in a moment.",
  identity_unavailable: "The sign-in service cannot be reached. Try again in a moment.",
  no_model_permitted: "No language model is permitted for this data here.",
  csrf_failed: "The request could not be verified. Reload the page.",
};

export function refusalSentence(code: string, message: string): string {
  return REFUSALS[code] ?? message;
}

export function Frame({ cell, user, onSignOut, children }: {
  cell: CellInfo | null;
  user?: Me["user"];
  onSignOut?: () => void;
  children: ReactNode;
}) {
  return (
    <main className="page">
      <header className="frame">
        <span className="tag" data-cell={cell?.cell ?? "unknown"}>{cell ? cell.label : "Unknown cell"}</span>
        <span className="demo">Demonstration: all data is synthetic</span>
        {user && (
          <span className="person">
            {user.display_name} ({user.job_roles.join(", ") || "no role"}){" "}
            <button type="button" onClick={onSignOut}>Sign out</button>
          </span>
        )}
      </header>
      {children}
    </main>
  );
}

export function SignIn({ cell, error, next }: { cell: CellInfo | null; error: string | null; next: string }) {
  return (
    <Frame cell={cell}>
      <h1>Investment federated platform</h1>
      <p>You are about to sign in to the {cell ? cell.label : "portal"}.</p>
      {error && <p className="refusal">{SIGN_IN_ERRORS[error] ?? "Sign-in did not succeed. Start again."}</p>}
      <a className="button" href={`/api/v1/auth/login?next=${encodeURIComponent(next)}`}>Sign in</a>
    </Frame>
  );
}

function Ask({ me, cell }: { me: Me; cell: CellInfo | null }) {
  const [contexts, setContexts] = useState<WorkingContext[] | null>(null);
  const [contextId, setContextId] = useState("");
  const [agent, setAgent] = useState("automatic");
  const [question, setQuestion] = useState("");
  const [refusal, setRefusal] = useState<string | null>(null);
  const [turn, setTurn] = useState<CreatedTurn | null>(null);
  const [view, setView] = useState<TurnView>(emptyTurn());
  const [asked, setAsked] = useState("");
  const closeStream = useRef<(() => void) | null>(null);

  useEffect(() => {
    getContexts()
      .then((items) => {
        setContexts(items);
        if (items.length) setContextId(items[0].context_id);
      })
      .catch((e) => handle(e));
    return () => closeStream.current?.();
  }, []);

  const context = contexts?.find((c) => c.context_id === contextId) ?? null;
  const chosen = context?.agents.find((a) => a.agent === agent) ?? null;
  const routes = chosen ? [chosen.model_route.route] : (context?.automatic_model_routes ?? []);
  const engines = chosen ? [chosen.model_route] : (context?.agents.map((a) => a.model_route) ?? []);
  const noModel = routes.length === 0 || routes.every((r) => r === "none");
  const running = turn !== null && view.done === null && !view.lost;

  function handle(e: unknown) {
    if (e instanceof ApiError) {
      if (e.status === 401) {
        window.location.assign("/signin?next=/");
        return;
      }
      setRefusal(refusalSentence(e.body.code, e.body.message) + (e.body.audit_ref ? ` (reference ${e.body.audit_ref})` : ""));
    } else {
      setRefusal("Something went wrong. Try again.");
    }
  }

  async function send() {
    setRefusal(null);
    closeStream.current?.();
    try {
      const created = await createTurn({
        question,
        context_id: contextId,
        conversation_id: null,
        agent,
        time: { mode: "latest" },
        shown_model_routes: routes.filter((r) => r !== "none"),
        build_if_missing: false,
        cross_region: null,
      });
      setAsked(question.trim());
      setTurn(created);
      setView(emptyTurn());
      closeStream.current = openTurnStream(created.events_url, (v) => {
        setView(v);
        if (v.done?.status === "answered" && (v.text === null || v.receipt === null)) {
          readTurn(created.turn_id)
            .then(({ turn: t }) => setView({ ...v, text: (t.answer as any)?.text ?? null, receipt: (t.receipt as any) ?? null }))
            .catch(handle);
        }
      });
    } catch (e) {
      handle(e);
    }
  }

  return (
    <Frame cell={cell} user={me.user} onSignOut={() => signOut().finally(() => window.location.assign("/signin"))}>
      <h1>Ask</h1>
      {contexts === null && <p>Loading your working contexts...</p>}
      {contexts !== null && contexts.length === 0 && (
        <p>You have no working context in the {cell?.label ?? "cell"}. Your entitlements are managed in the sign-in service.</p>
      )}
      {context && (
        <form className="ask" onSubmit={(e) => { e.preventDefault(); if (!running) void send(); }}>
          <label>
            Working context{" "}
            <select value={contextId} onChange={(e) => { setContextId(e.target.value); setAgent("automatic"); }}>
              {contexts!.map((c) => (
                <option key={c.context_id} value={c.context_id}>{c.label}</option>
              ))}
            </select>
          </label>
          <label>
            Agent{" "}
            <select value={agent} onChange={(e) => setAgent(e.target.value)}>
              <option value="automatic">Automatic</option>
              {context.agents.map((a) => (
                <option key={a.agent} value={a.agent}>{a.display_name}</option>
              ))}
            </select>
          </label>
          <textarea
            value={question}
            maxLength={2000}
            rows={3}
            placeholder="Type your question"
            onChange={(e) => setQuestion(e.target.value)}
          />
          <p className="route">
            {noModel
              ? "No language model is permitted for this data here."
              : `This question would go to: ${engines
                  .map((m) => `${m.route === "hosted" ? "the hosted model" : `the local model in the ${me.region} cell`}${m.engine === "stub" ? " (stub model)" : ""}`)
                  .filter((s, i, all) => all.indexOf(s) === i)
                  .join(" or ")}.`}
          </p>
          <button type="submit" disabled={running || noModel || question.trim() === ""}>Send</button>
        </form>
      )}
      {refusal && <p className="refusal">{refusal}</p>}
      {turn && (
        <section className="turn">
          <h2>{turn.title}</h2>
          {view.route && <p className="chip">{view.route.display_name} - {view.route.routed === "automatic" ? "chosen automatically" : "chosen by you"}</p>}
          {view.progress && <p className="progress">{view.progress}</p>}
          {view.lost && <p className="refusal">The connection was lost.</p>}
          {view.error && <p className="refusal">{refusalSentence(view.error.code, view.error.message)}</p>}
          {view.done?.status === "answered" && <AnswerView view={view} question={asked} />}
        </section>
      )}
    </Frame>
  );
}

/** A path of this site, or "/". */
export function localPath(value: string | null): string {
  return value && value.startsWith("/") && !value.startsWith("//") && !value.startsWith("/\\") ? value : "/";
}

export function App({ cell }: { cell: CellInfo | null }) {
  const [me, setMe] = useState<Me | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    getMe().then(setMe).catch(() => setFailed(true));
  }, []);
  const params = new URLSearchParams(window.location.search);
  if (failed) return <Frame cell={cell}><p className="refusal">The portal cannot be reached. Try again in a moment.</p></Frame>;
  if (me === null) return <Frame cell={cell}><p>Loading...</p></Frame>;
  if (!me.signed_in || window.location.pathname === "/signin") {
    if (me.signed_in) {
      window.location.assign(localPath(params.get("next")));
      return null;
    }
    return <SignIn cell={cell} error={params.get("error")} next={localPath(params.get("next"))} />;
  }
  return <Ask me={me} cell={cell} />;
}
