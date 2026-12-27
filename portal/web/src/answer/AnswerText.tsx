// The answer text (web.md 5.4): each marker [n] becomes a small numbered link that opens the
// Facts tab at that fact; a sentence with no marker whose citation is verified is shaded,
// with the note "not backed by a cited fact".

import type { Citation } from "../api/content";
import { useT } from "../i18n";
import { en } from "../i18n/messages/answer";
import { analyseAnswer } from "../lib/sentences";

export const NOT_BACKED = en.text.notBacked;

interface Props {
  text: string;
  citations: Citation[];
  onMarker: (marker: number) => void;
}

export function AnswerText({ text, citations, onMarker }: Props) {
  const t = useT().answer.text;
  const sentences = analyseAnswer(text, citations);
  return (
    <p className="answer-text">
      {sentences.map((s, i) => (
        <span key={i} className={s.backed ? "sentence" : "sentence unbacked"} data-backed={s.backed}>
          {s.pieces.map((p, j) =>
            p.kind === "text" ? (
              <span key={j}>{p.text}</span>
            ) : (
              <button
                key={j}
                type="button"
                className="marker"
                onClick={() => onMarker(p.marker)}
                aria-label={t.marker(p.marker)}
              >
                {p.marker}
              </button>
            ),
          )}
          {!s.backed && <small className="unbacked-note"> ({t.notBacked})</small>}{" "}
        </span>
      ))}
    </p>
  );
}
