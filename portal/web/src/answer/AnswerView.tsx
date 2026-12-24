// A finished turn (web.md 5.4): the answer, then the Evidence with five tabs. It is drawn only
// from a filed answer, which always has a receipt; the banner comes from the receipt alone.
//
// Branch 38 (the approved mock-up "Answer, Facts tab"): the question as a bubble, then one card
// with the agent, "Evidence verified", the answer with numbered citations, the dates and the
// model as labels, real tabs with counts (Facts, Graph, Time, Withheld, Receipt) and the
// feedback and pin under it.

import { Badge, Tabs } from "@mantine/core";
import { useState, type ReactNode } from "react";
import type { Context } from "../api/generated/model";
import type { FiledAnswer } from "../api/content";
import { formatDate } from "../lib/dates";
import { IconAlert, IconShieldCheck } from "../theme/icons";
import { AnswerText } from "./AnswerText";
import { factRows, FactsTab } from "./FactsTab";
import { graphOf } from "./graph";
import { GraphTab } from "./GraphTab";
import { modelWords, ReceiptTab } from "./ReceiptTab";
import { TimeTab } from "./TimeTab";
import { TurnCard } from "./TurnCard";
import { WithheldTab } from "./WithheldTab";

export const TABS = ["Facts", "Graph", "Time", "Withheld", "Receipt"] as const;
export type Tab = (typeof TABS)[number];

export function EvidenceBanner({ filed }: { filed: FiledAnswer }) {
  const r = filed.receipt;
  if (r.evidence_state === "verified") {
    return (
      <p className="banner banner-verified">
        <IconShieldCheck size={16} />
        Evidence verified
      </p>
    );
  }
  return (
    <p className="banner banner-incomplete">
      <IconAlert size={16} />
      Evidence incomplete: {r.dropped_items} item(s) could not be checked and were left out
    </p>
  );
}

/** The counts shown beside the tab names: facts, things drawn, items outside the view. */
export function tabCounts(filed: FiledAnswer): Partial<Record<Tab, { n: number; words: string }>> {
  const facts = factRows(filed.evidence, filed.answer.citations).length;
  const nodes = graphOf(filed.evidence, filed.answer.citations).nodes.length;
  const out: Partial<Record<Tab, { n: number; words: string }>> = {
    Facts: { n: facts, words: facts === 1 ? "1 fact" : `${facts} facts` },
    Graph: { n: nodes, words: nodes === 1 ? "1 thing drawn" : `${nodes} things drawn` },
  };
  if (filed.withheld) {
    const n = filed.withheld.items_outside_view;
    out.Withheld = { n, words: n === 1 ? "1 item outside your view" : `${n} items outside your view` };
  }
  return out;
}

function AnswerLabels({ filed }: { filed: FiledAnswer }) {
  const pair = filed.evidence.map((e) => e.envelope.time_pair).find((tp) => tp && (tp.as_of || tp.known_at));
  return (
    <div className="answer-labels">
      {pair?.as_of && (
        <Badge variant="light" color="gray" radius="xl" className="answer-label">
          True as of {formatDate(pair.as_of)}
        </Badge>
      )}
      {pair?.known_at && (
        <Badge variant="light" color="gray" radius="xl" className="answer-label">
          As known on {formatDate(pair.known_at)}
        </Badge>
      )}
      <Badge variant="light" color="gray" radius="xl" className="answer-label">
        {modelWords(filed.receipt.model)}
      </Badge>
    </div>
  );
}

export function AnswerView({
  filed,
  idPrefix,
  agent = null,
  head,
  footer,
  context = null,
  onAskAbout,
}: {
  filed: FiledAnswer;
  idPrefix: string;
  /** The agent that answered (its look); null: the look of Automatic. */
  agent?: string | null;
  /** The agent chip with "change", drawn in the card's head. */
  head?: ReactNode;
  /** Feedback and pin. */
  footer?: ReactNode;
  /** The conversation's context: which agents "Ask the <agent> about it" may offer. */
  context?: Context | null;
  /** "Ask the <agent> about it" on the Graph tab; without it the button is not offered. */
  onAskAbout?: (agent: string, question: string) => void;
}) {
  const [tab, setTab] = useState<Tab>("Facts");
  const [focusFactId, setFocusFactId] = useState<string | null>(null);
  const counts = tabCounts(filed);

  const openMarker = (marker: number) => {
    const citation = filed.answer.citations.find((c) => c.marker === marker);
    setTab("Facts");
    setFocusFactId(citation?.fact_id ?? null);
  };

  const showFact = (factId: string | null) => {
    setTab("Facts");
    setFocusFactId(factId);
  };

  return (
    <div className="answer">
      {filed.question !== null && <p className="question">{filed.question}</p>}
      <TurnCard agent={agent} head={head} right={<EvidenceBanner filed={filed} />} footer={footer} className="answer-card">
        <section className="answer-left" aria-label="Answer">
          <AnswerText text={filed.answer.text} citations={filed.answer.citations} onMarker={openMarker} />
          <AnswerLabels filed={filed} />
        </section>
        <section className="answer-right" aria-label="Evidence">
          <Tabs
            id={idPrefix}
            value={tab}
            onChange={(v) => v && setTab(v as Tab)}
            keepMounted={false}
            className="evidence-tabs"
          >
            <Tabs.List aria-label="Evidence">
              {TABS.map((t) => {
                const count = counts[t];
                return (
                  <Tabs.Tab
                    key={t}
                    value={t}
                    aria-describedby={count ? `${idPrefix}-count-${t}` : undefined}
                    rightSection={
                      count ? (
                        <span className="tab-count" aria-hidden="true">
                          {count.n}
                        </span>
                      ) : undefined
                    }
                  >
                    {t}
                  </Tabs.Tab>
                );
              })}
            </Tabs.List>
            {TABS.map((t) =>
              counts[t] ? (
                <span key={t} id={`${idPrefix}-count-${t}`} className="visually-hidden">
                  {counts[t]?.words}
                </span>
              ) : null,
            )}
            <Tabs.Panel value="Facts" className="evidence-panel">
              <FactsTab evidence={filed.evidence} citations={filed.answer.citations} focusFactId={focusFactId} />
            </Tabs.Panel>
            <Tabs.Panel value="Graph" className="evidence-panel">
              <GraphTab
                evidence={filed.evidence}
                citations={filed.answer.citations}
                agent={agent}
                context={context}
                onShowFact={showFact}
                onAskAbout={onAskAbout}
              />
            </Tabs.Panel>
            <Tabs.Panel value="Time" className="evidence-panel">
              <TimeTab evidence={filed.evidence} builds={filed.receipt.builds} />
            </Tabs.Panel>
            <Tabs.Panel value="Withheld" className="evidence-panel">
              <WithheldTab withheld={filed.withheld} />
            </Tabs.Panel>
            <Tabs.Panel value="Receipt" className="evidence-panel">
              <ReceiptTab receipt={filed.receipt} />
            </Tabs.Panel>
          </Tabs>
        </section>
      </TurnCard>
    </div>
  );
}
