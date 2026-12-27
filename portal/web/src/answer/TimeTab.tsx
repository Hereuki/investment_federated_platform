// The Time tab (web.md 5.4; design 4.4): the time pair always in words, the age of each view
// against what the agent accepts, and a note when live values are included.

import type { EvidenceItem, ReceiptBuild } from "../api/content";
import { messages, useLang, type Lang } from "../i18n";
import { formatDate, formatDateTime, formatDuration } from "../lib/dates";

/** "True as of 18 Dec 2026, as known on 21 Dec 2026". */
export function timePairWords(asOf: string | null, knownAt: string | null, lang: Lang = "en"): string {
  return messages(lang).answer.time.pair(formatDate(asOf, lang), formatDate(knownAt, lang));
}

export function buildWords(build: ReceiptBuild, lang: Lang = "en"): string {
  const t = messages(lang).answer.time;
  const parts = [t.built(formatDateTime(build.built_at, lang))];
  if (build.age_seconds !== null) parts.push(t.age(formatDuration(build.age_seconds, lang)));
  let text = parts.join(", ");
  if (build.max_age_seconds !== null) {
    text += t.accepts(formatDuration(build.max_age_seconds, lang));
  }
  return text;
}

interface Props {
  evidence: EvidenceItem[];
  builds: ReceiptBuild[];
}

export function TimeTab({ evidence, builds }: Props) {
  const { lang } = useLang();
  const t = messages(lang).answer.time;
  const pairs = [
    ...new Set(
      evidence
        .map((e) => e.envelope.time_pair)
        .filter((tp) => tp !== null && (tp.as_of !== null || tp.known_at !== null))
        .map((tp) => timePairWords(tp?.as_of ?? null, tp?.known_at ?? null, lang)),
    ),
  ];
  const live = evidence.some((e) => e.envelope.facts.some((f) => f.live));
  return (
    <div className="time-tab">
      {pairs.length === 0 ? (
        <p className="tab-line">{t.noPair}</p>
      ) : (
        pairs.map((p) => (
          <p key={p} className="tab-line tab-line-strong">
            {p}
          </p>
        ))
      )}
      {builds.map((b, i) => (
        <p key={b.build_id ?? i} className="tab-line">
          {buildWords(b, lang)}
        </p>
      ))}
      {live && <p className="note tab-line">{t.live}</p>}
    </div>
  );
}
