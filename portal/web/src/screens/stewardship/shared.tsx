// What the steward and oversight screens share: a table, the relayed reads (TanStack Query, in
// memory only and never kept after the screen closes), the refusal panel with its actions, the
// six reason codes of tokens.md 5.2, and the countdown of an all-walls window.
// Branch 38: the tables are Mantine tables that scroll sideways on a narrow screen.

import { NativeSelect, Table, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router";
import { signInUrl } from "../../api/base";
import { RefusalPanel } from "../../components/RefusalPanel";
import { asApiError } from "../../state/sendTurn";

export interface Column<T> {
  title: string;
  render: (row: T) => ReactNode;
}

export function DataTable<T>({ columns, rows, rowKey, empty, label }: {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  empty: string;
  label: string;
}) {
  if (rows.length === 0) {
    return (
      <Text c="dimmed" className="empty">
        {empty}
      </Text>
    );
  }
  return (
    <div className="table-scroll">
      <Table className="data-table" aria-label={label} highlightOnHover verticalSpacing="sm">
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th key={c.title || `column-${i}`} scope="col">
                {c.title || <span className="visually-hidden">Actions</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)}>
              {columns.map((c, i) => (
                <td key={c.title || `column-${i}`}>{c.render(row)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

/** A relayed read: in memory only, never kept after the screen closes (web.md 4.1). */
export function useRelay<T>(key: unknown[], read: () => Promise<T>, enabled = true) {
  return useQuery({ queryKey: ["relay", ...key], queryFn: read, enabled, staleTime: 0, gcTime: 0 });
}

/** A plain page load (the sign-in is never a fetch). One object, so that a test can watch it. */
export const pageNavigation = {
  assign(url: string): void {
    window.location.assign(url);
  },
};

/** The refusal of section 6, with the actions these screens offer. */
export function Refusal({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const err = asApiError(error);
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <RefusalPanel
      code={err.code}
      message={err.message}
      auditRef={err.auditRef}
      allow={(action) => action !== "try_again" || onRetry !== undefined}
      onAction={(action) => {
        if (action === "sign_in_again") pageNavigation.assign(signInUrl(location.pathname, true));
        else if (action === "try_again") onRetry?.();
        else if (action === "choose_context") navigate("/contexts");
        else if (action === "sign_in") navigate(`/signin?next=${encodeURIComponent(location.pathname)}`);
      }}
    />
  );
}

/** The six reason codes of tokens.md 5.2, shown as a list (there is no free-text field). */
export const REASONS: { code: string; label: string }[] = [
  { code: "inside_information", label: "Inside information" },
  { code: "client_instruction", label: "Client instruction" },
  { code: "regulatory_request", label: "Regulatory request" },
  { code: "data_subject_request", label: "Data subject request" },
  { code: "investigation", label: "Investigation" },
  { code: "correction", label: "Correction" },
];

export function reasonLabel(code: string): string {
  return REASONS.find((r) => r.code === code)?.label ?? code;
}

export function ReasonSelect({ id, value, onChange }: { id: string; value: string; onChange: (code: string) => void }) {
  return (
    <NativeSelect
      id={id}
      label="Reason"
      size="sm"
      className="reason-select"
      value={value}
      data={REASONS.map((r) => ({ value: r.code, label: r.label }))}
      onChange={(e) => onChange(e.currentTarget.value)}
    />
  );
}

/** The time left until `until` (an ISO time), counted down every second. */
export function Countdown({ until, prefix = "Time left" }: { until: string; prefix?: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const left = Math.max(0, Math.floor((Date.parse(until) - now) / 1000));
  const text = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  return (
    <span className="countdown" role="timer">
      {left > 0 ? `${prefix}: ${text}` : "The window has ended."}
    </span>
  );
}

/**
 * An entity address (<the platform's id base>/id/<class>/<id>, generated-layout.md) as its
 * opaque id; other values as they are. The host is not written here: the built files name no
 * address of another origin (WB9).
 */
export function shortValue(value: string | null): string {
  if (value === null) return "";
  const match = /^https?:\/\/[^/]+\/id\/[a-z_]+\/([^/]+)$/.exec(value);
  return match ? match[1] : value;
}

export const KIND_LABELS: Record<string, string> = {
  all_walls_session: "All-walls access",
  restriction_add: "Add a restriction",
  restriction_remove: "Lift a restriction",
  erasure: "Erasure",
};

export const STATUS_LABELS: Record<string, string> = {
  pending: "Waiting for a second person",
  approved: "Approved",
  rejected: "Refused",
  cancelled: "Cancelled",
  expired: "Expired",
  used: "Carried out",
};

/** "Done", "Not needed" or "Failed: <code>. Make a new request." (web.md 5.9). */
export function executionText(state: string, code: string | null): string {
  if (state === "done") return "Done";
  if (state === "not_needed") return "Not needed";
  return `Failed: ${code ?? "unknown"}. Make a new request.`;
}

export function when(value: string | null): string {
  return value ? value.replace("T", " ").replace("Z", " UTC") : "";
}
