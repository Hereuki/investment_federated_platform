// The answer text (web.md 5.4): each marker [n] becomes a small numbered link that opens the
// Facts tab at that fact; a sentence with no marker whose citation is verified is shaded,
// with the note "not backed by a cited fact".

import type { Citation } from "../api/content";
import { analyseAnswer } from "../lib/sentences";

export const NOT_BACKED = "not backed by a cited fact";

interface Props {
  text: string;
  citations: Citation[];
  onMarker: (marker: number) => void;
}

export function AnswerText({ text, citations, onMarker }: Props) {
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
                aria-label={`Fact ${p.marker}`}
              >
                {p.marker}
              </button>
            ),
          )}
          {!s.backed && <small className="unbacked-note"> ({NOT_BACKED})</small>}{" "}
        </span>
      ))}
    </p>
  );
}
