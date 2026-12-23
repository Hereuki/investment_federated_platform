// The oversight area (web.md 5.9): approval requests, restrictions, the audit look-up, and the
// request forms. Every form posts one approval request; nothing changes until a SECOND
// compliance officer approves it. The screen says so and never offers "Approve" on a person's
// own request; the platform refuses one person deciding alone even when the screen is bypassed
// (403 same_person). A changing action may answer 403 fresh_sign_in_required (rule 4.1).

import { useState } from "react";
import { NavLink, Route, Routes } from "react-router";
import type { Me } from "../../api/generated/model";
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
  KIND_LABELS,
  ReasonSelect,
  Refusal,
  STATUS_LABELS,
  executionText,
  reasonLabel,
  useRelay,
  when,
} from "./shared";

/** The ontology classes a restriction can name (the classes of the glossary that have ids). */
export const ENTITY_CLASSES = ["ifp:Issuer", "ifp:Instrument", "ifp:Fund", "ifp:Portfolio", "ifp:Mandate", "ifp:Client",
  "ifp:ClientContact", "ifp:DealEvent", "ifp:Engagement", "ifp:Holding", "ifp:FactorExposure", "ifp:Person"];

export const SECOND_PERSON = "A second person must decide; you cannot decide your own request.";

export function Oversight({ me }: { me: Me }) {
  return (
    <section className="area oversight">
      <h1>Oversight area</h1>
      <nav className="area-menu" aria-label="Oversight screens">
        <NavLink to="/oversight/approvals">Approval requests</NavLink>
        <NavLink to="/oversight/restrictions">Restrictions</NavLink>
        <NavLink to="/oversight/audit">Audit look-up</NavLink>
      </nav>
      <Routes>
        <Route index element={<p>Choose a screen above.</p>} />
        <Route path="approvals" element={<Approvals me={me} />} />
        <Route path="restrictions" element={<Restrictions />} />
        <Route path="audit" element={<AuditLookUp />} />
        <Route path="*" element={<p>There is no such page.</p>} />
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
    { title: "Kind", render: (a: Approval) => KIND_LABELS[a.kind] ?? a.kind },
    { title: "What", render: (a: Approval) => targetText(a) },
    { title: "Reason", render: (a: Approval) => reasonLabel(a.reason_code) },
    { title: "Asked", render: (a: Approval) => `${when(a.requested_at)}${mine(a) ? " (mine)" : ""}` },
    { title: "Status", render: (a: Approval) => STATUS_LABELS[a.status] ?? a.status },
    {
      title: "Result",
      render: (a: Approval) =>
        results[a.approval_id] ? executionText(results[a.approval_id].execution.state, results[a.approval_id].execution.code)
          : "",
    },
    {
      title: "",
      render: (a: Approval) =>
        a.status === "pending" && !mine(a) ? (
          <>
            <button type="button" onClick={() => void decide(a.approval_id, "approve")}>
              Approve
            </button>{" "}
            <button type="button" onClick={() => void decide(a.approval_id, "reject")}>
              Refuse
            </button>
          </>
        ) : mine(a) && (a.status === "pending" || a.status === "approved") ? (
          <button type="button" onClick={() => void cancel(a.approval_id)}>
            Cancel
          </button>
        ) : (
          ""
        ),
    },
  ];
  return (
    <div>
      <h2>Approval requests</h2>
      <p className="second-person">{SECOND_PERSON}</p>
      {error !== null && <Refusal error={error} />}
      {list.isPending && <p>Loading...</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <>
          <h3>Open</h3>
          <DataTable label="Open requests" rows={open} rowKey={(a) => a.approval_id} empty="No open request."
            columns={columns} />
          <h3>Decided</h3>
          <DataTable label="Decided requests" rows={decided} rowKey={(a) => a.approval_id} empty="No decided request."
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
      aria-label="Request erasure for a data subject"
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <h3>Request erasure for a data subject</h3>
      <p>
        After approval the stored texts about this subject can never be read again. The record that they existed
        remains.
      </p>
      <label htmlFor="erasure-subject">Subject id (person:&lt;id&gt; or data_subject:&lt;Class&gt;/&lt;id&gt;)</label>{" "}
      <input id="erasure-subject" value={subject} onChange={(e) => setSubject(e.target.value.trim())} />{" "}
      <ReasonSelect id="erasure-reason" value={reason} onChange={setReason} />{" "}
      <button type="submit" disabled={!valid}>
        Request erasure
      </button>
      {sent && <output className="notice">Request sent. A second compliance officer must approve it.</output>}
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
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  const lift = async (restrictionId: string) => {
    setError(null);
    try {
      await oversightDelete<Approval>(`restrictions/${restrictionId}`, { reason_code: reason });
      setLifting(null);
      setSent("Request to lift sent. The restriction stays in force until a second compliance officer approves it.");
    } catch (e) {
      setError(e);
    }
  };

  return (
    <div>
      <h2>Restrictions</h2>
      <p className="second-person">"Add" and "Lift" each start an approval request. {SECOND_PERSON}</p>
      <label>
        <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Also show lifted
        restrictions
      </label>
      {list.isPending && <p>Loading...</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label="Restrictions"
          rows={list.data.items}
          rowKey={(r) => r.restriction_id}
          empty="No restriction is in force."
          columns={[
            { title: "Entities", render: (r) => r.entities.map((e) => `${e.class} ${e.id}`).join(", ") },
            { title: "Reason", render: (r) => reasonLabel(r.reason_code) },
            { title: "Added", render: (r) => when(r.added_at) },
            { title: "Lifted", render: (r) => when(r.removed_at) },
            {
              title: "",
              render: (r) =>
                r.removed_at ? (
                  ""
                ) : lifting === r.restriction_id ? (
                  <span>
                    <ReasonSelect id={`lift-reason-${r.restriction_id}`} value={reason} onChange={setReason} />{" "}
                    <button type="button" onClick={() => void lift(r.restriction_id)}>
                      Ask to lift
                    </button>
                  </span>
                ) : (
                  <button type="button" onClick={() => setLifting(r.restriction_id)}>
                    Lift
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
      aria-label="Add a restriction"
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <h3>Add a restriction</h3>
      {rows.map((row) => (
        <p key={row.key}>
          <label htmlFor={`entity-class-${row.key}`}>Class</label>{" "}
          <select id={`entity-class-${row.key}`} value={row.class} onChange={(e) => change(row.key, { class: e.target.value })}>
            {ENTITY_CLASSES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>{" "}
          <label htmlFor={`entity-id-${row.key}`}>Id</label>{" "}
          <input id={`entity-id-${row.key}`} value={row.id} onChange={(e) => change(row.key, { id: e.target.value.trim() })} />
        </p>
      ))}
      <button type="button" disabled={rows.length >= 50} onClick={() => setRows((r) => [...r, { key: nextRowKey++, class: "ifp:Issuer", id: "" }])}>
        Add an entity
      </button>{" "}
      <ReasonSelect id="restriction-reason" value={reason} onChange={setReason} />{" "}
      <button type="submit" disabled={!valid}>
        Ask to add
      </button>
      {sent && (
        <output className="notice">Request sent. A second compliance officer must approve it on Approval requests.</output>
      )}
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
  return (
    <div>
      <h2>Audit reference look-up</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setAsked(reference);
        }}
      >
        <label htmlFor="audit-ref">Reference (evt_...)</label>{" "}
        <input id="audit-ref" value={reference} onChange={(e) => setReference(e.target.value.trim())} />{" "}
        <button type="submit" disabled={!/^evt_[0-9a-f]{32}$/.test(reference)}>
          Look up
        </button>
      </form>
      {one.isError && <Refusal error={one.error} />}
      {one.data && (
        <dl className="audit-event">
          <dt>Kind</dt>
          <dd>{one.data.event_type}</dd>
          <dt>Time</dt>
          <dd>{when(one.data.event_time)}</dd>
          <dt>Actor</dt>
          <dd>{one.data.actor ?? ""}</dd>
          <dt>Outcome</dt>
          <dd>{one.data.reason_code ? `${one.data.outcome} (${one.data.reason_code})` : one.data.outcome}</dd>
        </dl>
      )}
    </div>
  );
}
