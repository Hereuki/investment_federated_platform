// The steward area (web.md 5.8): read-only screens for data stewards and compliance officers,
// each a table over one relayed path, the query console, and "My requests" (how a data steward
// asks for all-walls access). The menu shows the area only when me.areas.steward; a screen
// opened by its address by anyone else shows the platform's refusal.

import { useState } from "react";
import { Link, NavLink, Route, Routes, useParams } from "react-router";
import type { Me } from "../../api/generated/model";
import { useT } from "../../i18n";
import {
  oversightGet,
  oversightPost,
  stewardGet,
  stewardPost,
  type Approval,
  type ConsoleAnswer,
  type Page,
  type StewardFact,
} from "../../api/relay";
import {
  Countdown,
  DataTable,
  ReasonSelect,
  Refusal,
  kindLabel,
  reasonLabel,
  shortValue,
  statusLabel,
  useRelay,
  when,
} from "./shared";

interface Term {
  term: string;
  kind: string;
  label: string;
  definition?: string;
  domain?: string;
  fibo_iri?: string | null;
}

interface Product {
  product_id: string;
  family?: string;
  owner?: string;
  contract_version?: string;
  quality?: { score: string; target: string; below_target: boolean } | null;
  freshness?: { freshness_ok: boolean; last_loaded_at: string | null } | null;
}

interface ContractItem {
  contract: string;
  version: string;
  caller: string;
  display_name: string;
  projection: string;
  purpose: string;
  surface: string;
  operations: string[];
  platform_operations: string[];
  max_build_age_hours: number | null;
}

interface Build {
  build_id: string;
  projection: string;
  wall_scope: string;
  time_mode: string;
  as_of: string;
  known_at: string;
  status: string;
  slot_no: number | null;
  published_at: string | null;
}

interface FeedbackItem {
  turn_id: string;
  rating: string;
  category: string;
  incident: boolean;
  recorded_at: string;
  audit_ref: string;
}

const SCREENS = ["glossary", "data-products", "contracts", "builds", "feedback", "console", "approvals"];

export function Steward({ me }: { me: Me }) {
  const words = useT().stewardship;
  const t = words.steward;
  return (
    <section className="area steward">
      <h1>{t.title}</h1>
      <nav className="area-menu" aria-label={t.screensLabel}>
        {SCREENS.map((path) => (
          <NavLink key={path} to={`/steward/${path}`}>
            {t.screens[path]}
          </NavLink>
        ))}
      </nav>
      <Routes>
        <Route index element={<p>{t.index}</p>} />
        <Route path="glossary" element={<Glossary />} />
        <Route path="data-products" element={<DataProducts />} />
        <Route path="data-products/:productId" element={<DataProduct />} />
        <Route path="contracts" element={<Contracts />} />
        <Route path="builds" element={<Builds />} />
        <Route path="feedback" element={<Feedback />} />
        <Route path="console" element={<Console me={me} />} />
        <Route path="approvals" element={<MyRequests />} />
        <Route path="*" element={<p>{words.common.noSuchPage}</p>} />
      </Routes>
    </section>
  );
}

// ------------------------------------------------------------------ glossary

function Glossary() {
  const [q, setQ] = useState("");
  const [asked, setAsked] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const list = useRelay(["glossary", asked], () => stewardGet<Page<Term>>("glossary", { q: asked, limit: 50 }));
  const detail = useRelay(["glossary-term", open], () => stewardGet<Term>(`glossary/${open}`), open !== null);
  const all = useT();
  const t = all.stewardship.steward.glossary;
  return (
    <div>
      <h2>{t.title}</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setAsked(q);
        }}
      >
        <label htmlFor="glossary-q">{t.search}</label> <input id="glossary-q" value={q} onChange={(e) => setQ(e.target.value)} />{" "}
        <button type="submit">{t.search}</button>
      </form>
      {list.isPending && <p>{all.app.loading}</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label={t.label}
          rows={list.data.items}
          rowKey={(term) => term.term}
          empty={t.empty}
          columns={[
            { title: t.term, render: (term) => <button type="button" className="link" onClick={() => setOpen(term.term)}>{term.term}</button> },
            { title: t.termLabel, render: (term) => term.label },
            { title: t.definition, render: (term) => term.definition ?? "" },
            { title: t.domain, render: (term) => term.domain ?? "" },
            {
              title: t.fibo,
              render: (term) =>
                term.fibo_iri ? (
                  <a href={term.fibo_iri} rel="noreferrer noopener" target="_blank">
                    {t.fiboCounterpart}
                  </a>
                ) : (
                  ""
                ),
            },
          ]}
        />
      )}
      {open !== null && detail.data && (
        <div className="detail" aria-label={t.detailLabel}>
          <h3>{detail.data.term}</h3>
          <p>
            {detail.data.label} ({detail.data.kind})
          </p>
          {detail.data.definition && <p>{detail.data.definition}</p>}
        </div>
      )}
      {open !== null && detail.isError && <Refusal error={detail.error} />}
    </div>
  );
}

// ------------------------------------------------------------------ data products

function DataProducts() {
  const list = useRelay(["products"], () => stewardGet<Page<Product>>("data-products", { limit: 200 }));
  const all = useT();
  const t = all.stewardship.steward.products;
  return (
    <div>
      <h2>{t.title}</h2>
      {list.isPending && <p>{all.app.loading}</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label={t.label}
          rows={list.data.items}
          rowKey={(p) => p.product_id}
          empty={t.empty}
          columns={[
            { title: t.product, render: (p) => <Link to={`/steward/data-products/${p.product_id}`}>{p.product_id}</Link> },
            { title: t.owner, render: (p) => p.owner ?? "" },
            { title: t.contract, render: (p) => p.contract_version ?? "" },
            {
              title: t.quality,
              render: (p) => (p.quality ? t.qualityScore(p.quality.score, p.quality.target) : t.notMeasured),
            },
            {
              title: t.freshness,
              render: (p) => (p.freshness ? (p.freshness.freshness_ok ? t.fresh : t.stale) : t.notLoaded),
            },
          ]}
        />
      )}
    </div>
  );
}

function DataProduct() {
  const { productId = "" } = useParams();
  const one = useRelay(["product", productId], () =>
    stewardGet<{ product: Product; lineage: { upstream?: { product_id: string; depth: number }[] } }>(
      `data-products/${productId}`,
    ),
  );
  const all = useT();
  const t = all.stewardship.steward.product;
  return (
    <div>
      <h2>{t.title(productId)}</h2>
      {one.isPending && <p>{all.app.loading}</p>}
      {one.isError && <Refusal error={one.error} onRetry={() => void one.refetch()} />}
      {one.data && (
        <>
          <p>{t.ownerContract(one.data.product.owner ?? "", one.data.product.contract_version ?? "")}</p>
          <h3>{t.lineage}</h3>
          <DataTable
            label={t.lineage}
            rows={one.data.lineage.upstream ?? []}
            rowKey={(u) => u.product_id}
            empty={t.empty}
            columns={[
              { title: t.input, render: (u) => u.product_id },
              { title: t.depth, render: (u) => String(u.depth) },
            ]}
          />
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ contracts, builds, feedback

function Contracts() {
  const list = useRelay(["contracts"], () => stewardGet<Page<ContractItem>>("contracts"));
  const all = useT();
  const t = all.stewardship.steward.contracts;
  return (
    <div>
      <h2>{t.title}</h2>
      {list.isPending && <p>{all.app.loading}</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label={t.label}
          rows={list.data.items}
          rowKey={(c) => c.contract}
          empty={t.empty}
          columns={[
            { title: t.contract, render: (c) => `${c.display_name} (${c.contract} ${c.version})` },
            { title: t.caller, render: (c) => c.caller },
            { title: t.purpose, render: (c) => c.purpose },
            { title: t.surface, render: (c) => c.surface },
            { title: t.operations, render: (c) => [...c.operations, ...c.platform_operations].join(", ") },
            { title: t.oldestView, render: (c) => (c.max_build_age_hours ? t.hours(c.max_build_age_hours) : "") },
          ]}
        />
      )}
    </div>
  );
}

function Builds() {
  const list = useRelay(["builds"], () => stewardGet<Page<Build>>("builds"));
  const all = useT();
  const t = all.stewardship.steward.builds;
  return (
    <div>
      <h2>{t.title}</h2>
      {list.isPending && <p>{all.app.loading}</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label={t.label}
          rows={list.data.items}
          rowKey={(b) => b.build_id}
          empty={t.empty}
          columns={[
            { title: t.agent, render: (b) => b.projection },
            { title: t.context, render: (b) => b.wall_scope },
            { title: t.timePair, render: (b) => t.timePairText(b.time_mode, b.as_of, when(b.known_at)) },
            { title: t.built, render: (b) => when(b.published_at) },
            { title: t.slot, render: (b) => (b.slot_no === null ? "" : String(b.slot_no)) },
          ]}
        />
      )}
    </div>
  );
}

function Feedback() {
  const list = useRelay(["feedback"], () => stewardGet<Page<FeedbackItem>>("feedback", { limit: 100 }));
  const all = useT();
  const t = all.stewardship.steward.feedback;
  return (
    <div>
      <h2>{t.title}</h2>
      <p>{t.note}</p>
      {list.isPending && <p>{all.app.loading}</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label={t.label}
          rows={list.data.items}
          rowKey={(f) => f.audit_ref}
          empty={t.empty}
          columns={[
            { title: t.turn, render: (f) => <code>{f.turn_id}</code> },
            { title: t.rating, render: (f) => f.rating },
            { title: t.category, render: (f) => `${f.category}${f.incident ? t.incident : ""}` },
            { title: t.date, render: (f) => when(f.recorded_at) },
          ]}
        />
      )}
    </div>
  );
}

// ------------------------------------------------------------------ the query console

/** The person's own approved all-walls windows that are still valid. */
function validWindows(items: Approval[], sub: string | undefined): Approval[] {
  const now = Date.now();
  return items.filter(
    (a) =>
      a.kind === "all_walls_session" &&
      a.status === "approved" &&
      a.requested_by === sub &&
      a.valid_until !== null &&
      Date.parse(a.valid_until) > now,
  );
}

// The first query shown, per console operation (web.md 5.8: the language is the one operation the
// list offers: Cypher on a steward copy).
const SAMPLE_QUERY: Record<string, string> = {
  cypher: "MATCH (f:Fund)\nRETURN f.id AS fund, f.name AS name\nORDER BY fund LIMIT 20",
};

function Console({ me }: { me: Me }) {
  const t = useT().stewardship.steward.console;
  const officer = me.areas.oversight;
  const [query, setQuery] = useState<string | null>(null);
  const [allWalls, setAllWalls] = useState(false);
  const [approvalId, setApprovalId] = useState<string>("");
  const [answer, setAnswer] = useState<ConsoleAnswer | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const operations = useRelay(["console-operations"], () => stewardGet<Page<{ operation: string; summary: string }>>(
    "console/operations",
  ));
  const operation = operations.data?.items[0]?.operation ?? "cypher";
  const text = query ?? SAMPLE_QUERY[operation] ?? "";
  const approvals = useRelay(["my-approvals"], () => oversightGet<Page<Approval>>("approvals", { kind: "all_walls_session" }),
    !officer);
  const windows = validWindows(approvals.data?.items ?? [], me.user?.sub);
  const chosen = windows.find((w) => w.approval_id === approvalId) ?? windows[0];
  const needsSecondPerson = allWalls && !officer && chosen === undefined;

  const run = async () => {
    setBusy(true);
    setError(null);
    setAnswer(null);
    try {
      setAnswer(
        await stewardPost<ConsoleAnswer>("console/queries", {
          operation,
          parameters: { query: text, limit: 200 },
          all_walls: allWalls,
          approval_id: allWalls && !officer ? (chosen?.approval_id ?? null) : null,
        }),
      );
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const facts = answer?.envelope.facts ?? [];
  const names = facts.length > 0 ? Object.keys(facts[0].values) : [];
  return (
    <div>
      <h2>{t.title}</h2>
      <p>{operations.data?.items[0]?.summary ?? t.summary}</p>
      <label htmlFor="console-query">{t.query}</label>
      <textarea id="console-query" rows={6} value={text} onChange={(e) => setQuery(e.target.value)} />
      <div className="all-walls">
        <label>
          <input type="checkbox" checked={allWalls} onChange={(e) => setAllWalls(e.target.checked)} /> {t.allWalls}
        </label>
        {allWalls && officer && <p>{t.officerNote}</p>}
        {allWalls && !officer && windows.length > 0 && (
          <p>
            <label htmlFor="console-approval">{t.approvedRequest}</label>{" "}
            <select id="console-approval" value={chosen?.approval_id ?? ""} onChange={(e) => setApprovalId(e.target.value)}>
              {windows.map((w) => (
                <option key={w.approval_id} value={w.approval_id}>
                  {w.approval_id}
                </option>
              ))}
            </select>{" "}
            {chosen?.valid_until && <Countdown until={chosen.valid_until} />}
          </p>
        )}
        {needsSecondPerson && (
          <p className="second-person">
            {t.needsSecondPerson}{" "}
            <Link to="/steward/approvals">{t.requestAccess}</Link>
          </p>
        )}
      </div>
      <button type="button" disabled={busy || needsSecondPerson || text.trim() === ""} onClick={() => void run()}>
        {t.run}
      </button>
      {error !== null && <Refusal error={error} />}
      {answer && (
        <div className="console-answer">
          {answer.copy_loaded_at && (
            <p className="copy-loaded">{t.copyLoaded(answer.copy_loaded_at.replace("T", " ").replace("Z", ""))}</p>
          )}
          {answer.copy_loaded_at && !answer.all_walls && <p>{t.restrictedHidden}</p>}
          <p>
            {t.rows(facts.length)}
            {answer.envelope.truncated ? t.cut : ""}
            {t.verifiedReference} <code>{answer.audit_ref}</code>
            {answer.all_walls ? t.allWallsBasis(answer.all_walls_basis) : t.behindNoWall}
          </p>
          <DataTable
            label={t.factsLabel}
            rows={facts}
            rowKey={(f) => f.fact_id}
            empty={t.empty}
            columns={names.map((name) => ({ title: name, render: (f: StewardFact) => shortValue(f.values[name]) }))}
          />
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ my requests

export function MyRequests() {
  const [reason, setReason] = useState("investigation");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const list = useRelay(["my-requests"], () => oversightGet<Page<Approval>>("approvals"));
  const words = useT().stewardship;
  const t = words.steward.requests;

  const request = async () => {
    setError(null);
    try {
      await oversightPost<Approval>("approvals", { kind: "all_walls_session", target: {}, reason_code: reason });
      setAsking(false);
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

  return (
    <div>
      <h2>{t.title}</h2>
      <p>{t.note}</p>
      {!asking ? (
        <button type="button" onClick={() => setAsking(true)}>
          {t.requestAccess}
        </button>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void request();
          }}
        >
          <ReasonSelect id="all-walls-reason" value={reason} onChange={setReason} />{" "}
          <button type="submit">{t.send}</button>
        </form>
      )}
      {error !== null && <Refusal error={error} />}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label={t.label}
          rows={list.data.items}
          rowKey={(a) => a.approval_id}
          empty={t.empty}
          columns={[
            { title: words.common.kind, render: (a) => kindLabel(words, a.kind) },
            { title: words.common.reason, render: (a) => reasonLabel(words, a.reason_code) },
            { title: words.common.status, render: (a) => statusLabel(words, a.status) },
            { title: t.decidedBy, render: (a) => a.decided_by ?? "" },
            {
              title: t.validUntil,
              render: (a) =>
                a.status === "approved" && a.valid_until ? (
                  <>
                    {when(a.valid_until)} <Countdown until={a.valid_until} />
                  </>
                ) : (
                  ""
                ),
            },
            {
              title: "",
              render: (a) =>
                a.status === "pending" || a.status === "approved" ? (
                  <button type="button" onClick={() => void cancel(a.approval_id)}>
                    {words.common.cancel}
                  </button>
                ) : (
                  ""
                ),
            },
          ]}
        />
      )}
    </div>
  );
}
