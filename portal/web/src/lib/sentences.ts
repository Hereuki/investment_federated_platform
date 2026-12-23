// The sentence rule of the answer text (web.md 5.4), computed in the browser from `text`
// and `citations`:
//
// - a sentence ends at ".", "!" or "?" followed by white space or the end of the text, and
//   takes any markers "[n]" that follow it directly;
// - a sentence with no marker whose citation has `verified: true` is shaded, with the note
//   "not backed by a cited fact".

import type { Citation } from "../api/content";

export type Piece = { kind: "text"; text: string } | { kind: "marker"; marker: number };

export interface Sentence {
  pieces: Piece[];
  markers: number[];
  backed: boolean;
}

const MARKER = /\[(\d+)\]/g;

function toPieces(text: string): Piece[] {
  const pieces: Piece[] = [];
  let last = 0;
  for (const m of text.matchAll(MARKER)) {
    const at = m.index ?? 0;
    if (at > last) pieces.push({ kind: "text", text: text.slice(last, at) });
    pieces.push({ kind: "marker", marker: Number(m[1]) });
    last = at + m[0].length;
  }
  if (last < text.length) pieces.push({ kind: "text", text: text.slice(last) });
  return pieces;
}

/** Splits the answer text into sentences; each keeps its markers. */
export function splitSentences(text: string): string[] {
  const out: string[] = [];
  let start = 0;
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    const next = text[i + 1];
    if ((ch === "." || ch === "!" || ch === "?") && (next === undefined || /\s/.test(next))) {
      let end = i + 1;
      // markers that follow directly (after white space) belong to this sentence
      const rest = /^(\s*\[\d+\])+/.exec(text.slice(end));
      if (rest) end += rest[0].length;
      out.push(text.slice(start, end));
      // the white space between two sentences goes with neither
      while (end < text.length && /\s/.test(text[end])) end += 1;
      start = end;
      i = end;
      continue;
    }
    i += 1;
  }
  if (start < text.length && text.slice(start).trim()) out.push(text.slice(start));
  return out;
}

export function analyseAnswer(text: string, citations: Citation[]): Sentence[] {
  const verified = new Set(citations.filter((c) => c.verified).map((c) => c.marker));
  return splitSentences(text).map((sentence) => {
    const pieces = toPieces(sentence);
    const markers = pieces.flatMap((p) => (p.kind === "marker" ? [p.marker] : []));
    return { pieces, markers, backed: markers.some((m) => verified.has(m)) };
  });
}
