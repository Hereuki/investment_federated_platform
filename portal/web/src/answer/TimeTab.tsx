// The Time tab (web.md 5.4; design 4.4): the time pair always in words, the age of each view
// against what the agent accepts, and a note when live values are included.

import type { EvidenceItem, ReceiptBuild } from "../api/content";
import { formatDate, formatDateTime, formatDuration } from "../lib/dates";

/** "True as of 18 Dec 2026, as known on 21 Dec 2026". */
export function timePairWords(asOf: string | null, knownAt: string | null): string {
  return `True as of ${formatDate(asOf)}, as known on ${formatDate(knownAt)}`;
}

export function buildWords(build: ReceiptBuild): string {
  const parts = [`View built ${formatDateTime(build.built_at)}`];
  if (build.age_seconds !== null) parts.push(`${formatDuration(build.age_seconds)} old`);
  let text = parts.join(", ");
  if (build.max_age_seconds !== null) {
    text += `; this agent accepts views up to ${formatDuration(build.max_age_seconds)} old`;
  }
  return text;
}

interface Props {
  evidence: EvidenceItem[];
  builds: ReceiptBuild[];
}

export function TimeTab({ evidence, builds }: Props) {
  const pairs = [
    ...new Set(
      evidence
        .map((e) => e.envelope.time_pair)
        .filter((tp) => tp !== null && (tp.as_of !== null || tp.known_at !== null))
        .map((tp) => timePairWords(tp?.as_of ?? null, tp?.known_at ?? null)),
    ),
  ];
  const live = evidence.some((e) => e.envelope.facts.some((f) => f.live));
  return (
    <div className="time-tab">
      {pairs.length === 0 ? (
        <p className="tab-line">No time pair was reported for this answer.</p>
      ) : (
        pairs.map((p) => (
          <p key={p} className="tab-line tab-line-strong">
            {p}
          </p>
        ))
      )}
      {builds.map((b, i) => (
        <p key={b.build_id ?? i} className="tab-line">
          {buildWords(b)}
        </p>
      ))}
      {live && <p className="note tab-line">Includes live values</p>}
    </div>
  );
}
