// The context picker (web.md 5.2): "Where are you working?", one card per context.
// Choosing a card keeps the choice in memory, calls PUT /api/v1/contexts/last and opens /ask.

import { useState } from "react";
import { useNavigate } from "react-router";
import type { Me } from "../api/generated/model";
import { rememberContext } from "../api/portal";
import { barrierLabel, CellSwitch } from "../components/Frame";
import { RefusalPanel } from "../components/RefusalPanel";
import { useMemory } from "../state/memory";
import { useContexts } from "../state/queries";
import { asApiError } from "../state/sendTurn";

export function ContextPicker({ me }: { me: Me }) {
  const contexts = useContexts({ refetchOnMount: "always" });
  const { chooseContext } = useMemory();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);

  const choose = async (contextId: string) => {
    setBusy(true);
    chooseContext(contextId);
    try {
      await rememberContext(contextId);
    } catch (e) {
      // Only a hint for the next visit: the choice in memory still holds.
      const err = asApiError(e);
      if (err.code === "unauthenticated") return;
    } finally {
      setBusy(false);
    }
    navigate("/ask");
  };

  if (contexts.isPending) return <p>Loading your working contexts...</p>;
  if (contexts.isError) {
    const err = asApiError(contexts.error);
    return (
      <RefusalPanel code={err.code} message={err.message} auditRef={err.auditRef} onAction={() => void contexts.refetch()} />
    );
  }

  const items = contexts.data.items;
  return (
    <section className="contexts">
      <h1>Where are you working?</h1>
      {items.length === 0 ? (
        <div className="empty">
          <p>
            You have no working context in the {me.region} cell. Your entitlements are managed in the sign-in
            service.
          </p>
          <CellSwitch me={me} />
        </div>
      ) : (
        <ul className="cards">
          {items.map((c) => (
            <li key={c.context_id}>
              <button type="button" className="card" disabled={busy} onClick={() => void choose(c.context_id)}>
                <span className="card-title">{c.label}</span>
                {c.last_used && <span className="last-used">last used</span>}
                <span className="card-line">
                  Region {c.region} - <span className={`barrier barrier-${c.barrier}`}>{barrierLabel(c.barrier)}</span>
                </span>
                <span className="card-line">Agents: {c.agents.map((a) => a.display_name).join(", ")}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
