// A refusal is a panel, not a route (web.md, section 6): one plain sentence, the audit
// reference when there is one (with a copy button), and at most one action. A refusal that
// arrives as an HTTP error and one that arrives as an `error` event look the same.
//
// Branch 38: a notice with a title (the kind of refusal), the platform's sentence word for word,
// the reference, and the next step as a button.

import { Button } from "@mantine/core";
import { useLang, useT } from "../i18n";
import { actionLabel, refusalText, refusalTitle, type RefusalAction } from "../text/refusals";
import { IconAlert } from "../theme/icons";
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
  const { lang } = useLang();
  const t = useT();
  const text = refusalText(code, message, lang);
  const action = text.action;
  const showAction =
    action !== null && action !== "reload_contexts" && onAction !== undefined && (allow ? allow(action) : true);
  return (
    <div className="refusal" role="alert" data-code={code}>
      <span className="refusal-icon">
        <IconAlert size={20} />
      </span>
      <div className="refusal-body">
        <p className="refusal-title">{refusalTitle(code, lang)}</p>
        <p className="refusal-sentence">{sentence ?? text.sentence}</p>
        {auditRef && (
          <p className="refusal-ref">
            {t.screens.refusals.reference} <code>{auditRef}</code> <CopyButton value={auditRef} />
          </p>
        )}
        {showAction && (
          <Button size="xs" variant="default" className="refusal-action" onClick={() => onAction(action)}>
            {actionLabel(action, lang)}
          </Button>
        )}
      </div>
    </div>
  );
}
