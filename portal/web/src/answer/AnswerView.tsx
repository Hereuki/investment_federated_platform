// A finished turn in two columns (web.md 5.4): the answer on the left, the Evidence with five
// tabs on the right. It is drawn only from a filed answer, which always has a receipt; the
// banner comes from the receipt alone.

import { useState, type KeyboardEvent } from "react";
import type { FiledAnswer } from "../api/content";
import { AnswerText } from "./AnswerText";
import { FactsTab } from "./FactsTab";
import { GraphTab } from "./GraphTab";
import { ReceiptTab } from "./ReceiptTab";
import { TimeTab } from "./TimeTab";
import { WithheldTab } from "./WithheldTab";

const TABS = ["Facts", "Graph", "Time", "Withheld", "Receipt"] as const;
type Tab = (typeof TABS)[number];

export function EvidenceBanner({ filed }: { filed: FiledAnswer }) {
  const r = filed.receipt;
  if (r.evidence_state === "verified") {
    return <p className="banner banner-verified">Evidence verified</p>;
  }
  return (
    <p className="banner banner-incomplete">
      Evidence incomplete: {r.dropped_items} item(s) could not be checked and were left out
    </p>
  );
}

export function AnswerView({ filed, idPrefix }: { filed: FiledAnswer; idPrefix: string }) {
  const [tab, setTab] = useState<Tab>("Facts");
  const [focusFactId, setFocusFactId] = useState<string | null>(null);

  const openMarker = (marker: number) => {
    const citation = filed.answer.citations.find((c) => c.marker === marker);
    setTab("Facts");
    setFocusFactId(citation?.fact_id ?? null);
  };

  const onTabKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const i = TABS.indexOf(tab);
    if (event.key === "ArrowRight") setTab(TABS[(i + 1) % TABS.length]);
    if (event.key === "ArrowLeft") setTab(TABS[(i + TABS.length - 1) % TABS.length]);
  };

  return (
    <div className="answer-columns">
      <section className="answer-left" aria-label="Answer">
        {filed.question !== null && <p className="question">{filed.question}</p>}
        <EvidenceBanner filed={filed} />
        <AnswerText text={filed.answer.text} citations={filed.answer.citations} onMarker={openMarker} />
      </section>
      <section className="answer-right" aria-label="Evidence">
        <div role="tablist" aria-label="Evidence">
          {TABS.map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              id={`${idPrefix}-tab-${t}`}
              aria-selected={tab === t}
              aria-controls={`${idPrefix}-panel`}
              tabIndex={tab === t ? 0 : -1}
              onClick={() => setTab(t)}
              onKeyDown={onTabKey}
            >
              {t}
            </button>
          ))}
        </div>
        <div role="tabpanel" id={`${idPrefix}-panel`} aria-labelledby={`${idPrefix}-tab-${tab}`}>
          {tab === "Facts" && (
            <FactsTab evidence={filed.evidence} citations={filed.answer.citations} focusFactId={focusFactId} />
          )}
          {tab === "Graph" && <GraphTab evidence={filed.evidence} citations={filed.answer.citations} idPrefix={idPrefix} />}
          {tab === "Time" && <TimeTab evidence={filed.evidence} builds={filed.receipt.builds} />}
          {tab === "Withheld" && <WithheldTab withheld={filed.withheld} />}
          {tab === "Receipt" && <ReceiptTab receipt={filed.receipt} />}
        </div>
      </section>
    </div>
  );
}
