// The oversight area (web.md 5.9): approval requests, restrictions, the audit look-up, and the
// request forms. Every form posts one approval request; nothing changes until a SECOND
// compliance officer approves it. The screen says so and never offers "Approve" on a person's
// own request; the platform refuses one person deciding alone even when the screen is bypassed
// (403 same_person). A changing action may answer 403 fresh_sign_in_required (rule 4.1).

import { useState } from "react";
import { NavLink, Route, Routes } from "react-router";
import type { Me } from "../../api/generated/model";
import { messages, useT } from "../../i18n";
import {
  oversightDelete,
  oversightGet,
  oversightPost,
  type Approval,
  type Decision,
  type Entity,
  type Page,
  type Restriction,
} from "../../api/relay";
import {
  DataTable,
  ReasonSelect,
  Refusal,
  executionText,
  kindLabel,
  reasonLabel,
  statusLabel,
  useRelay,
  when,
} from "./shared";

/** The ontology classes a restriction can name (the classes of the glossary that have ids). */
export const ENTITY_CLASSES = ["ifp:Issuer", "ifp:Instrument", "ifp:Fund", "ifp:Portfolio", "ifp:Mandate", "ifp:Client",
  "ifp:ClientContact", "ifp:DealEvent", "ifp:Engagement", "ifp:Holding", "ifp:FactorExposure", "ifp:Person"];

/** The sentence in English (the tests look for it); the screens show it in the language in use. */
export const SECOND_PERSON = messages("en").stewardship.oversight.secondPerson;

export function Oversight({ me }: { me: Me }) {
  const words = useT().stewardship;
  const t = words.oversight;
  return (
    <section className="area oversight">
      <h1>{t.title}</h1>
      <nav className="area-menu" aria-label={t.screensLabel}>
        <NavLink to="/oversight/approvals">{t.menuApprovals}</NavLink>
        <NavLink to="/oversight/restrictions">{t.menuRestrictions}</NavLink>
        <NavLink to="/oversight/audit">{t.menuAudit}</NavLink>
      </nav>
      <Routes>
        <Route index element={<p>{words.common.chooseScreen}</p>} />
        <Route path="approvals" element={<Approvals me={me} />} />
        <Route path="restrictions" element={<Restrictions />} />
        <Route path="audit" element={<AuditLookUp />} />
        <Route path="*" element={<p>{words.common.noSuchPage}</p>} />
      </Routes>
    </section>
  );
}

function targetText(a: Approval): string {
  const target = a.target as { entities?: Entity[]; restriction_id?: string; subject_id?: string };
  if (target.entities) return target.entities.map((e) => `${e.class} ${e.id}`).join(", ");
  return target.restriction_id ?? target.subject_id ?? "";
}

// ------------------------------------------------------------------ approval requests

function Approvals({ me }: { me: Me }) {
  const list = useRelay(["approvals"], () => oversightGet<Page<Approval>>("approvals", { limit: 200 }));
  const [results, setResults] = useState<Record<string, Decision>>({});
  const [error, setError] = useState<unknown>(null);
  const mine = (a: Approval) => a.requested_by === me.user?.sub;
  const all = useT();
  const words = all.stewardship;
  const t = words.oversight.approvals;

  const decide = async (approvalId: string, decision: "approve" | "reject") => {
    setError(null);
    try {
      const answer = await oversightPost<Decision>(`approvals/${approvalId}/decision`, { decision });
      setResults((r) => ({ ...r, [approvalId]: answer }));
      await list.refetch();
    } catch (e) {
      setError(e);
    }
  };
  const cancel = async (approvalId: string) => {
    setError(null);
    try {
      await oversightPost<Approval>(`approvals/${approvalId}/cancel`);
      await list.refetch();
    } catch (e) {
      setError(e);
    }
  };

  const items = list.data?.items ?? [];
  const open = items.filter((a) => a.status === "pending");
  const decided = items.filter((a) => a.status !== "pending");
  const columns = [
    { title: words.common.kind, render: (a: Approval) => kindLabel(words, a.kind) },
    { title: t.what, render: (a: Approval) => targetText(a) },
    { title: words.common.reason, render: (a: Approval) => reasonLabel(words, a.reason_code) },
    { title: t.asked, render: (a: Approval) => `${when(a.requested_at)}${mine(a) ? t.mine : ""}` },
    { title: words.common.status, render: (a: Approval) => statusLabel(words, a.status) },
    {
      title: t.result,
      render: (a: Approval) =>
        results[a.approval_id]
          ? executionText(words, results[a.approval_id].execution.state, results[a.approval_id].execution.code)
          : "",
    },
    {
      title: "",
      render: (a: Approval) =>
        a.status === "pending" && !mine(a) ? (
          <>
            <button type="button" onClick={() => void decide(a.approval_id, "approve")}>
              {t.approve}
            </button>{" "}
            <button type="button" onClick={() => void decide(a.approval_id, "reject")}>
              {t.refuse}
            </button>
          </>
        ) : mine(a) && (a.status === "pending" || a.status === "approved") ? (
          <button type="button" onClick={() => void cancel(a.approval_id)}>
            {words.common.cancel}
          </button>
        ) : (
          ""
        ),
    },
  ];
  return (
    <div>
      <h2>{t.title}</h2>
      <p className="second-person">{words.oversight.secondPerson}</p>
      {error !== null && <Refusal error={error} />}
      {list.isPending && <p>{all.app.loading}</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <>
          <h3>{t.open}</h3>
          <DataTable label={t.openLabel} rows={open} rowKey={(a) => a.approval_id} empty={t.openEmpty}
            columns={columns} />
          <h3>{t.decided}</h3>
          <DataTable label={t.decidedLabel} rows={decided} rowKey={(a) => a.approval_id} empty={t.decidedEmpty}
            columns={columns} />
        </>
      )}
      <ErasureForm onSent={() => void list.refetch()} />
    </div>
  );
}

function ErasureForm({ onSent }: { onSent: () => void }) {
  const [subject, setSubject] = useState("");
  const [reason, setReason] = useState("data_subject_request");
  const t = useT().stewardship.oversight.erasure;
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const valid = /^(person:[A-Za-z0-9_.:@+=,#-]{1,180}|data_subject:[A-Za-z][A-Za-z0-9_]{0,60}\/[A-Za-z0-9_.:@+=,#-]{1,120})$/
    .test(subject);
  const send = async () => {
    setError(null);
    setSent(false);
    try {
      await oversightPost<Approval>("approvals", { kind: "erasure", target: { subject_id: subject }, reason_code: reason });
      setSent(true);
      onSent();
    } catch (e) {
      setError(e);
    }
  };
  return (
    <form
      className="request-form"
      aria-label={t.title}
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <h3>{t.title}</h3>
      <p>{t.note}</p>
      <label htmlFor="erasure-subject">{t.subject}</label>{" "}
      <input id="erasure-subject" value={subject} onChange={(e) => setSubject(e.target.value.trim())} />{" "}
      <ReasonSelect id="erasure-reason" value={reason} onChange={setReason} />{" "}
      <button type="submit" disabled={!valid}>
        {t.submit}
      </button>
      {sent && <output className="notice">{t.sent}</output>}
      {error !== null && <Refusal error={error} />}
    </form>
  );
}

// ------------------------------------------------------------------ restrictions

function Restrictions() {
  const [showAll, setShowAll] = useState(false);
  const list = useRelay(["restrictions", showAll], () =>
    oversightGet<Page<Restriction> & { last_restriction_change_at: string | null }>("restrictions", {
      state: showAll ? "all" : "active",
    }),
  );
  const [lifting, setLifting] = useState<string | null>(null);
  const [reason, setReason] = useState("correction");
  const all = useT();
  const words = all.stewardship;
  const t = words.oversight.restrictions;
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  const lift = async (restrictionId: string) => {
    setError(null);
    try {
      await oversightDelete<Approval>(`restrictions/${restrictionId}`, { reason_code: reason });
      setLifting(null);
      setSent(t.liftSent);
    } catch (e) {
      setError(e);
    }
  };

  return (
    <div>
      <h2>{t.title}</h2>
      <p className="second-person">
        {t.addAndLift} {words.oversight.secondPerson}
      </p>
      <label>
        <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> {t.showLifted}
      </label>
      {list.isPending && <p>{all.app.loading}</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label={t.label}
          rows={list.data.items}
          rowKey={(r) => r.restriction_id}
          empty={t.empty}
          columns={[
            { title: t.entities, render: (r) => r.entities.map((e) => `${e.class} ${e.id}`).join(", ") },
            { title: words.common.reason, render: (r) => reasonLabel(words, r.reason_code) },
            { title: t.added, render: (r) => when(r.added_at) },
            { title: t.lifted, render: (r) => when(r.removed_at) },
            {
              title: "",
              render: (r) =>
                r.removed_at ? (
                  ""
                ) : lifting === r.restriction_id ? (
                  <span>
                    <ReasonSelect id={`lift-reason-${r.restriction_id}`} value={reason} onChange={setReason} />{" "}
                    <button type="button" onClick={() => void lift(r.restriction_id)}>
                      {t.askToLift}
                    </button>
                  </span>
                ) : (
                  <button type="button" onClick={() => setLifting(r.restriction_id)}>
                    {t.lift}
                  </button>
                ),
            },
          ]}
        />
      )}
      {sent && <output className="notice">{sent}</output>}
      {error !== null && <Refusal error={error} />}
      <AddRestrictionForm />
    </div>
  );
}

interface EntityRow extends Entity {
  key: number;
}

let nextRowKey = 1;

function AddRestrictionForm() {
  const [rows, setRows] = useState<EntityRow[]>(() => [{ key: nextRowKey++, class: "ifp:Issuer", id: "" }]);
  const [reason, setReason] = useState("inside_information");
  const t = useT().stewardship.oversight.addRestriction;
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const valid = rows.length >= 1 && rows.length <= 50 && rows.every((r) => /^[A-Za-z0-9][A-Za-z0-9_.:/@+=,#-]{0,199}$/.test(r.id));
  const change = (key: number, value: Partial<Entity>) =>
    setRows((current) => current.map((row) => (row.key === key ? { ...row, ...value } : row)));
  const send = async () => {
    setError(null);
    setSent(false);
    try {
      const entities = rows.map((row) => ({ class: row.class, id: row.id }));
      await oversightPost<Approval>("restrictions", { entities, reason_code: reason });
      setSent(true);
    } catch (e) {
      setError(e);
    }
  };
  return (
    <form
      className="request-form"
      aria-label={t.title}
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <h3>{t.title}</h3>
      {rows.map((row) => (
        <p key={row.key}>
          <label htmlFor={`entity-class-${row.key}`}>{t.class}</label>{" "}
          <select id={`entity-class-${row.key}`} value={row.class} onChange={(e) => change(row.key, { class: e.target.value })}>
            {ENTITY_CLASSES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>{" "}
          <label htmlFor={`entity-id-${row.key}`}>{t.id}</label>{" "}
          <input id={`entity-id-${row.key}`} value={row.id} onChange={(e) => change(row.key, { id: e.target.value.trim() })} />
        </p>
      ))}
      <button type="button" disabled={rows.length >= 50} onClick={() => setRows((r) => [...r, { key: nextRowKey++, class: "ifp:Issuer", id: "" }])}>
        {t.addEntity}
      </button>{" "}
      <ReasonSelect id="restriction-reason" value={reason} onChange={setReason} />{" "}
      <button type="submit" disabled={!valid}>
        {t.submit}
      </button>
      {sent && <output className="notice">{t.sent}</output>}
      {error !== null && <Refusal error={error} />}
    </form>
  );
}

// ------------------------------------------------------------------ audit look-up

interface AuditEvent {
  event_id: string;
  event_type: string;
  event_time: string;
  actor: string | null;
  outcome: string;
  reason_code: string | null;
}

function AuditLookUp() {
  const [reference, setReference] = useState("");
  const [asked, setAsked] = useState<string | null>(null);
  const one = useRelay(["audit", asked], () => oversightGet<AuditEvent>(`audit/${asked}`), asked !== null);
  const words = useT().stewardship;
  const t = words.oversight.audit;
  return (
    <div>
      <h2>{t.title}</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setAsked(reference);
        }}
      >
        <label htmlFor="audit-ref">{t.reference}</label>{" "}
        <input id="audit-ref" value={reference} onChange={(e) => setReference(e.target.value.trim())} />{" "}
        <button type="submit" disabled={!/^evt_[0-9a-f]{32}$/.test(reference)}>
          {t.lookUp}
        </button>
      </form>
      {one.isError && <Refusal error={one.error} />}
      {one.data && (
        <dl className="audit-event">
          <dt>{words.common.kind}</dt>
          <dd>{one.data.event_type}</dd>
          <dt>{t.time}</dt>
          <dd>{when(one.data.event_time)}</dd>
          <dt>{t.actor}</dt>
          <dd>{one.data.actor ?? ""}</dd>
          <dt>{t.outcome}</dt>
          <dd>{one.data.reason_code ? `${one.data.outcome} (${one.data.reason_code})` : one.data.outcome}</dd>
        </dl>
      )}
    </div>
  );
}
