// Under a finished answer (web.md 5.4): feedback and the pin.
//
// Feedback is a rating and a category, never text (fix B4): "Helpful" (1, helpful) or
// "Not helpful", which asks for one of four reasons. There is no text field. After
// "I should not be able to see this" the screen says that compliance has been told: the
// platform raises an incident for it. "Pin" / "Unpin" put the answer in the Library.

import { Button, Group } from "@mantine/core";
import { useState } from "react";
import type { FeedbackRequest } from "../api/generated/model";
import { ApiError } from "../api/http";
import { giveFeedback, pinTurn, unpinTurn } from "../api/portal";
import { RefusalPanel } from "../components/RefusalPanel";
import { useT } from "../i18n";
import { en } from "../i18n/messages/answer";
import { asApiError } from "../state/sendTurn";

/** The four reasons, with their English labels; the screen shows them in the interface language. */
export const REASONS: { category: Exclude<FeedbackRequest["category"], "helpful">; label: string }[] = (
  ["wrong", "stale", "missing_source", "should_not_see"] as const
).map((category) => ({ category, label: en.actions.reasons[category] }));

export const THANKS = en.actions.thanks;
export const THANKS_INCIDENT = en.actions.thanksIncident;

export interface FeedbackShown {
  rating: number;
  category: string;
}

function Feedback({ turnId, initial }: { turnId: string; initial: FeedbackShown | null }) {
  const t = useT().answer.actions;
  const [given, setGiven] = useState<FeedbackShown | null>(initial);
  const [asking, setAsking] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const send = async (feedback: FeedbackRequest) => {
    setSending(true);
    setError(null);
    try {
      const recorded = await giveFeedback(turnId, feedback);
      setGiven({ rating: recorded.rating, category: recorded.category });
      setAsking(false);
    } catch (e) {
      setError(asApiError(e));
    } finally {
      setSending(false);
    }
  };

  return (
    <fieldset className="feedback">
      <legend className="visually-hidden">{t.feedback}</legend>
      {given ? (
        <p className="feedback-thanks">{given.category === "should_not_see" ? t.thanksIncident : t.thanks}</p>
      ) : (
        <>
          <Group gap="xs">
            <Button
              variant="default"
              size="xs"
              disabled={sending}
              onClick={() => void send({ rating: 1, category: "helpful" })}
            >
              {t.helpful}
            </Button>
            <Button variant="default" size="xs" disabled={sending} aria-expanded={asking} onClick={() => setAsking(!asking)}>
              {t.notHelpful}
            </Button>
          </Group>
          {asking && (
            <ul className="reasons" aria-label={t.whyNot}>
              {REASONS.map((r) => (
                <li key={r.category}>
                  <Button
                    variant="light"
                    color="gray"
                    size="xs"
                    disabled={sending}
                    onClick={() => void send({ rating: -1, category: r.category })}
                  >
                    {t.reasons[r.category]}
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {error && <RefusalPanel code={error.code} message={error.message} auditRef={error.auditRef} />}
    </fieldset>
  );
}

function Pin({ turnId, initial }: { turnId: string; initial: boolean }) {
  const t = useT().answer.actions;
  const [pinned, setPinned] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const toggle = async () => {
    setBusy(true);
    setError(null);
    try {
      const state = pinned ? await unpinTurn(turnId) : await pinTurn(turnId);
      setPinned(state.pinned);
    } catch (e) {
      setError(asApiError(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="pin">
      <Button variant="subtle" size="xs" disabled={busy} aria-pressed={pinned} onClick={() => void toggle()}>
        {pinned ? t.unpin : t.pin}
      </Button>
      {error && <RefusalPanel code={error.code} message={error.message} auditRef={error.auditRef} />}
    </div>
  );
}

export function TurnActions({
  turnId,
  pinned = false,
  feedback = null,
}: {
  turnId: string;
  pinned?: boolean;
  feedback?: FeedbackShown | null;
}) {
  return (
    <div className="turn-actions">
      <Feedback turnId={turnId} initial={feedback} />
      <Pin turnId={turnId} initial={pinned} />
    </div>
  );
}
