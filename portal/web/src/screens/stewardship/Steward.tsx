// The steward area (web.md 5.8): read-only screens for data stewards and compliance officers,
// each a table over one relayed path, the query console, and "My requests" (how a data steward
// asks for all-walls access). The menu shows the area only when me.areas.steward; a screen
// opened by its address by anyone else shows the platform's refusal.

import { useState } from "react";
import { Link, NavLink, Route, Routes, useParams } from "react-router";
import type { Me } from "../../api/generated/model";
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
  KIND_LABELS,
  ReasonSelect,
  Refusal,
  STATUS_LABELS,
  reasonLabel,
  shortValue,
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

const SCREENS: [string, string][] = [
  ["glossary", "Glossary"],
  ["data-products", "Data products"],
  ["contracts", "Contracts"],
  ["builds", "Live views"],
  ["feedback", "Feedback"],
  ["console", "Query console"],
  ["approvals", "My requests"],
];

export function Steward({ me }: { me: Me }) {
  return (
    <section className="area steward">
      <h1>Steward area</h1>
      <nav className="area-menu" aria-label="Steward screens">
        {SCREENS.map(([path, title]) => (
          <NavLink key={path} to={`/steward/${path}`}>
            {title}
          </NavLink>
        ))}
      </nav>
      <Routes>
        <Route index element={<p>Choose a screen above. Every screen is read-only.</p>} />
        <Route path="glossary" element={<Glossary />} />
        <Route path="data-products" element={<DataProducts />} />
        <Route path="data-products/:productId" element={<DataProduct />} />
        <Route path="contracts" element={<Contracts />} />
        <Route path="builds" element={<Builds />} />
        <Route path="feedback" element={<Feedback />} />
        <Route path="console" element={<Console me={me} />} />
        <Route path="approvals" element={<MyRequests />} />
        <Route path="*" element={<p>There is no such page.</p>} />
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
  return (
    <div>
      <h2>Glossary and ontology terms</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setAsked(q);
        }}
      >
        <label htmlFor="glossary-q">Search</label> <input id="glossary-q" value={q} onChange={(e) => setQ(e.target.value)} />{" "}
        <button type="submit">Search</button>
      </form>
      {list.isPending && <p>Loading...</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label="Glossary"
          rows={list.data.items}
          rowKey={(t) => t.term}
          empty="No term matches."
          columns={[
            { title: "Term", render: (t) => <button type="button" className="link" onClick={() => setOpen(t.term)}>{t.term}</button> },
            { title: "Label", render: (t) => t.label },
            { title: "Definition", render: (t) => t.definition ?? "" },
            { title: "Domain", render: (t) => t.domain ?? "" },
            {
              title: "FIBO",
              render: (t) =>
                t.fibo_iri ? (
                  <a href={t.fibo_iri} rel="noreferrer noopener" target="_blank">
                    FIBO counterpart
                  </a>
                ) : (
                  ""
                ),
            },
          ]}
        />
      )}
      {open !== null && detail.data && (
        <div className="detail" aria-label="Term">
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
  return (
    <div>
      <h2>Data products</h2>
      {list.isPending && <p>Loading...</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label="Data products"
          rows={list.data.items}
          rowKey={(p) => p.product_id}
          empty="No data product behind no wall."
          columns={[
            { title: "Product", render: (p) => <Link to={`/steward/data-products/${p.product_id}`}>{p.product_id}</Link> },
            { title: "Owner", render: (p) => p.owner ?? "" },
            { title: "Contract", render: (p) => p.contract_version ?? "" },
            {
              title: "Quality",
              render: (p) => (p.quality ? `${p.quality.score} (target ${p.quality.target})` : "not measured yet"),
            },
            {
              title: "Freshness",
              render: (p) => (p.freshness ? (p.freshness.freshness_ok ? "fresh" : "stale") : "not loaded yet"),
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
  return (
    <div>
      <h2>Data product {productId}</h2>
      {one.isPending && <p>Loading...</p>}
      {one.isError && <Refusal error={one.error} onRetry={() => void one.refetch()} />}
      {one.data && (
        <>
          <p>
            Owner {one.data.product.owner ?? ""}; contract {one.data.product.contract_version ?? ""}
          </p>
          <h3>Lineage</h3>
          <DataTable
            label="Lineage"
            rows={one.data.lineage.upstream ?? []}
            rowKey={(u) => u.product_id}
            empty="No input product."
            columns={[
              { title: "Input product", render: (u) => u.product_id },
              { title: "Depth", render: (u) => String(u.depth) },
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
  return (
    <div>
      <h2>Agent contracts and their approved operations</h2>
      {list.isPending && <p>Loading...</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label="Contracts"
          rows={list.data.items}
          rowKey={(c) => c.contract}
          empty="No contract."
          columns={[
            { title: "Contract", render: (c) => `${c.display_name} (${c.contract} ${c.version})` },
            { title: "Caller", render: (c) => c.caller },
            { title: "Purpose", render: (c) => c.purpose },
            { title: "Surface", render: (c) => c.surface },
            { title: "Operations", render: (c) => [...c.operations, ...c.platform_operations].join(", ") },
            { title: "Oldest view", render: (c) => (c.max_build_age_hours ? `${c.max_build_age_hours} hours` : "") },
          ]}
        />
      )}
    </div>
  );
}

function Builds() {
  const list = useRelay(["builds"], () => stewardGet<Page<Build>>("builds"));
  return (
    <div>
      <h2>Live views</h2>
      {list.isPending && <p>Loading...</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label="Live views"
          rows={list.data.items}
          rowKey={(b) => b.build_id}
          empty="No live view behind no wall."
          columns={[
            { title: "Agent", render: (b) => b.projection },
            { title: "Context", render: (b) => b.wall_scope },
            { title: "Time pair", render: (b) => `${b.time_mode}: true as of ${b.as_of}, known on ${when(b.known_at)}` },
            { title: "Built", render: (b) => when(b.published_at) },
            { title: "Slot", render: (b) => (b.slot_no === null ? "" : String(b.slot_no)) },
          ]}
        />
      )}
    </div>
  );
}

function Feedback() {
  const list = useRelay(["feedback"], () => stewardGet<Page<FeedbackItem>>("feedback", { limit: 100 }));
  return (
    <div>
      <h2>Feedback queue</h2>
      <p>Ratings and categories only: a person's feedback has no text.</p>
      {list.isPending && <p>Loading...</p>}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label="Feedback"
          rows={list.data.items}
          rowKey={(f) => f.audit_ref}
          empty="No feedback yet."
          columns={[
            { title: "Turn", render: (f) => <code>{f.turn_id}</code> },
            { title: "Rating", render: (f) => f.rating },
            { title: "Category", render: (f) => `${f.category}${f.incident ? " (incident)" : ""}` },
            { title: "Date", render: (f) => when(f.recorded_at) },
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
// list offers; SPARQL until branch 54, Cypher when oversight-service offers "cypher").
const SAMPLE_QUERY: Record<string, string> = {
  sparql: "PREFIX ifp: <https://ifp.example/ontology#>\nSELECT ?f ?n WHERE { ?f a ifp:Fund ; ifp:name ?n } LIMIT 20",
  cypher: "MATCH (f:Fund)\nRETURN f.id AS fund, f.name AS name\nORDER BY fund LIMIT 20",
};

function Console({ me }: { me: Me }) {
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
  const operation = operations.data?.items[0]?.operation ?? "sparql";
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
      <h2>Query console</h2>
      <p>{operations.data?.items[0]?.summary ?? "Read-only SPARQL query over the records in place."}</p>
      <label htmlFor="console-query">Query</label>
      <textarea id="console-query" rows={6} value={text} onChange={(e) => setQuery(e.target.value)} />
      <div className="all-walls">
        <label>
          <input type="checkbox" checked={allWalls} onChange={(e) => setAllWalls(e.target.checked)} /> All walls
        </label>
        {allWalls && officer && <p>As a compliance officer you see across walls for 30 minutes after your sign-in.</p>}
        {allWalls && !officer && windows.length > 0 && (
          <p>
            <label htmlFor="console-approval">Approved request</label>{" "}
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
            All walls needs a request approved by a compliance officer, a second person.{" "}
            <Link to="/steward/approvals">Request all-walls access</Link>
          </p>
        )}
      </div>
      <button type="button" disabled={busy || needsSecondPerson || text.trim() === ""} onClick={() => void run()}>
        Run
      </button>
      {error !== null && <Refusal error={error} />}
      {answer && (
        <div className="console-answer">
          {answer.copy_loaded_at && (
            <p className="copy-loaded">Copy of the records loaded at {answer.copy_loaded_at.replace("T", " ").replace("Z", "")}, UTC</p>
          )}
          {answer.copy_loaded_at && !answer.all_walls && <p>Rows about restricted entities are not shown.</p>}
          <p>
            {facts.length} rows{answer.envelope.truncated ? " (cut at the limit)" : ""}; verified; reference{" "}
            <code>{answer.audit_ref}</code>
            {answer.all_walls ? `; all walls (${answer.all_walls_basis})` : "; behind no wall only"}
          </p>
          <DataTable
            label="Facts"
            rows={facts}
            rowKey={(f) => f.fact_id}
            empty="No row."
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
      <h2>My requests</h2>
      <p>A compliance officer must approve each request. An approval lasts 30 minutes.</p>
      {!asking ? (
        <button type="button" onClick={() => setAsking(true)}>
          Request all-walls access
        </button>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void request();
          }}
        >
          <ReasonSelect id="all-walls-reason" value={reason} onChange={setReason} />{" "}
          <button type="submit">Send the request</button>
        </form>
      )}
      {error !== null && <Refusal error={error} />}
      {list.isError && <Refusal error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <DataTable
          label="My requests"
          rows={list.data.items}
          rowKey={(a) => a.approval_id}
          empty="No request yet."
          columns={[
            { title: "Kind", render: (a) => KIND_LABELS[a.kind] ?? a.kind },
            { title: "Reason", render: (a) => reasonLabel(a.reason_code) },
            { title: "Status", render: (a) => STATUS_LABELS[a.status] ?? a.status },
            { title: "Decided by", render: (a) => a.decided_by ?? "" },
            {
              title: "Valid until",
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
                    Cancel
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
