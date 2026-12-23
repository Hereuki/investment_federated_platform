// A refusal is a panel, not a route (web.md, section 6): one plain sentence, the audit
// reference when there is one (with a copy button), and at most one action. A refusal that
// arrives as an HTTP error and one that arrives as an `error` event look the same.

import { ACTION_LABELS, refusalText, type RefusalAction } from "../text/refusals";
import { CopyButton } from "./CopyButton";

interface Props {
  code: string;
  message: string;
  auditRef: string | null;
  /** Called with the action of the code; without it no button is drawn. */
  onAction?: (action: RefusalAction) => void;
  /** Some actions only make sense when offered (e.g. "Build one" needs can_build). */
  allow?: (action: RefusalAction) => boolean;
  /** A sentence that replaces the table's (a turn that can no longer be opened). */
  sentence?: string;
}

export function RefusalPanel({ code, message, auditRef, onAction, allow, sentence }: Props) {
  const text = refusalText(code, message);
  const action = text.action;
  const showAction =
    action !== null && action !== "reload_contexts" && onAction !== undefined && (allow ? allow(action) : true);
  return (
    <div className="refusal" role="alert" data-code={code}>
      <p className="refusal-sentence">{sentence ?? text.sentence}</p>
      {auditRef && (
        <p className="refusal-ref">
          Reference: <code>{auditRef}</code> <CopyButton value={auditRef} />
        </p>
      )}
      {showAction && (
        <button type="button" onClick={() => onAction(action)}>
          {ACTION_LABELS[action]}
        </button>
      )}
    </div>
  );
}
