// The Withheld tab (web.md 5.5, fix B5): counts only, never content, and never a count for
// one answer, one entity or one type. Only the four sentences of src/text/withheld.ts are
// drawn, whatever other fields arrive: the component takes the parsed counts, nothing else.

import type { Withheld } from "../api/content";
import { STANDING_NOTICE, outsideViewSentence, sourceLeftOutSentence } from "../text/withheld";

export function WithheldTab({ withheld }: { withheld: Withheld | null }) {
  if (!withheld) return <p className="tab-line">Nothing was reported as withheld for this answer.</p>;
  return (
    <div className="withheld-tab">
      <p className="tab-line tab-line-strong">{outsideViewSentence(withheld.items_outside_view)}</p>
      {withheld.standing_restriction_notice && <p className="tab-line notice-line">{STANDING_NOTICE}</p>}
      {withheld.sources_left_out.map((dp) => (
        <p key={dp} className="tab-line">
          {sourceLeftOutSentence(dp)}
        </p>
      ))}
    </div>
  );
}
