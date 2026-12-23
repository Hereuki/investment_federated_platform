// The frame around every screen (web.md 4.3): cell badge, cell switch, context band, demo
// banner, menu and person. The menu hides areas a person cannot use; that is presentation
// only, every call is checked by the platform.

import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { NavLink, useNavigate } from "react-router";
import type { Context, Me } from "../api/generated/model";
import { ApiError } from "../api/http";
import { signOut } from "../api/portal";
import { useMemory } from "../state/memory";
import { ME_KEY, useChosenContext } from "../state/queries";
import { RefusalPanel } from "./RefusalPanel";

export function cellLabel(region: string): string {
  return `${region} cell`;
}

const BARRIERS: Record<string, string> = {
  mandate: "Mandate",
  restricted_list: "Restricted list",
  none: "No barrier",
};

export function barrierLabel(barrier: string): string {
  return BARRIERS[barrier] ?? barrier;
}

export function CellBadge({ me }: { me: Me }) {
  return (
    <span className="cell-badge" data-cell={me.cell}>
      {cellLabel(me.region)}
    </span>
  );
}

/** A plain link to the other cell's portal. Nothing is carried over. */
export function CellSwitch({ me }: { me: Me }) {
  const others = me.cells.filter((c) => !c.current && c.cell !== me.cell && /^https?:\/\/[^/]/.test(c.url));
  if (others.length === 0) return null;
  return (
    <span className="cell-switch">
      {others.map((c) => (
        <a key={c.cell} href={c.url}>
          Go to the {c.region} cell
        </a>
      ))}
    </span>
  );
}

export function ContextBand({ me, context }: { me: Me; context: Context | null }) {
  return (
    <div className="context-band" aria-label="Working context">
      {context ? (
        <>
          <span className="context-label">{context.label}</span>{" "}
          <span className={`barrier barrier-${context.barrier}`}>{barrierLabel(context.barrier)}</span>{" "}
          <span>- {cellLabel(me.region)}</span>
        </>
      ) : (
        <span>No working context chosen</span>
      )}
    </div>
  );
}

function Person({ me }: { me: Me }) {
  const queryClient = useQueryClient();
  const { forgetAll } = useMemory();
  const navigate = useNavigate();
  const [error, setError] = useState<ApiError | null>(null);
  if (!me.user) return null;

  const onSignOut = async () => {
    setError(null);
    try {
      await signOut();
    } catch (e) {
      if (e instanceof ApiError && e.code !== "unauthenticated") {
        setError(e);
        return;
      }
    }
    forgetAll();
    queryClient.removeQueries();
    await queryClient.fetchQuery({ queryKey: ME_KEY });
    navigate("/signin", { replace: true });
  };

  return (
    <div className="person">
      <span className="person-name">{me.user.display_name ?? me.user.username ?? me.user.sub}</span>
      {me.user.job_roles.length > 0 && <span className="person-roles">{me.user.job_roles.join(", ")}</span>}
      <button type="button" onClick={() => void onSignOut()}>
        Sign out
      </button>
      {error && <RefusalPanel code={error.code} message={error.message} auditRef={error.auditRef} />}
    </div>
  );
}

function Menu({ me }: { me: Me }) {
  return (
    <nav className="menu" aria-label="Menu">
      <NavLink to="/ask">Ask</NavLink>
      <NavLink to="/history">History</NavLink>
      <NavLink to="/library">Library</NavLink>
      <NavLink to="/help">Help</NavLink>
      {me.areas.steward && <NavLink to="/steward">Steward</NavLink>}
      {me.areas.oversight && <NavLink to="/oversight">Oversight</NavLink>}
    </nav>
  );
}

function SignedInParts({ me }: { me: Me }) {
  const { context } = useChosenContext();
  return (
    <>
      <div className="frame-row">
        <Menu me={me} />
        <Person me={me} />
      </div>
      <ContextBand me={me} context={context} />
    </>
  );
}

export function Frame({ me, children }: { me: Me; children: ReactNode }) {
  return (
    <div className="frame">
      <header className="frame-header">
        <div className="frame-row">
          <span className="product">Investment federated platform</span>
          <CellBadge me={me} />
          <CellSwitch me={me} />
        </div>
        <p className="demo-banner">Demonstration: all data is synthetic</p>
        {me.signed_in && <SignedInParts me={me} />}
      </header>
      <main className="frame-main">{children}</main>
    </div>
  );
}
