// The sentences of the Withheld tab (web.md 5.5). Counts only, never content, and never a
// count for one answer or one entity. The wording of the first and the third sentence is
// subject to compliance sign-off: change it here only.

export function outsideViewSentence(count: number): string {
  if (count <= 0) return "Nothing in this area is outside your view.";
  const lead = count === 1 ? "1 item is outside your view. It sits" : `${count} items are outside your view. They sit`;
  return `${lead} behind information barriers you are not on the inside of. This number describes the whole view, not this answer.`;
}

export const STANDING_NOTICE =
  "Restrictions in this cell have changed since this view was built. Some results may be unavailable until the next build.";

export function sourceLeftOutSentence(dataProduct: string): string {
  return `${dataProduct} is not part of this view: it does not record when its data became known, so it cannot be shown for an earlier date.`;
}
