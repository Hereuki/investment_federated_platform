// The Receipt tab (web.md 5.4): the audit reference (with a copy button), which model
// answered and where it ran, the plan mode, the operations used, the versions and the builds.

import type { Receipt, ReceiptModel } from "../api/content";
import { CopyButton } from "../components/CopyButton";
import { messages, useLang, type Lang } from "../i18n";
import { buildWords } from "./TimeTab";

export function modelWords(model: ReceiptModel, lang: Lang = "en"): string {
  const t = messages(lang).answer.receipt;
  const name = model.name ?? model.engine ?? t.unnamed;
  if (model.route === "hosted") return t.hostedModel(name);
  return t.localModel(name, model.ran_in ?? null);
}

const VERSION_KEYS = ["contract", "ontology", "mapping", "policy", "release"] as const;

export function ReceiptTab({ receipt }: { receipt: Receipt }) {
  const { lang } = useLang();
  const t = messages(lang).answer.receipt;
  return (
    <dl className="receipt">
      <div>
        <dt>{t.auditRef}</dt>
        <dd>
          <code>{receipt.audit_ref}</code> <CopyButton value={receipt.audit_ref} />
        </dd>
      </div>
      <div>
        <dt>{t.model}</dt>
        <dd>{modelWords(receipt.model, lang)}</dd>
      </div>
      {receipt.model.plan_mode && (
        <div>
          <dt>{t.planMode}</dt>
          <dd>{receipt.model.plan_mode}</dd>
        </div>
      )}
      <div>
        <dt>{t.operations}</dt>
        <dd>
          {receipt.operations.length === 0 ? (
            t.none
          ) : (
            <ul>
              {receipt.operations.map((op, i) => (
                <li key={`${op.name}-${i}`}>
                  {op.name}
                  {op.template_version ? t.templateVersion(op.template_version) : ""}
                </li>
              ))}
            </ul>
          )}
        </dd>
      </div>
      {VERSION_KEYS.filter((key) => receipt.versions[key]).map((key) => (
        <div key={key}>
          <dt>{t.versions[key]}</dt>
          <dd>
            <code>{receipt.versions[key]}</code>
          </dd>
        </div>
      ))}
      <div>
        <dt>{t.builds}</dt>
        <dd>
          {receipt.builds.length === 0 ? (
            t.none
          ) : (
            <ul>
              {receipt.builds.map((b, i) => (
                <li key={b.build_id ?? i}>
                  {b.build_id && <code>{b.build_id}</code>} {buildWords(b, lang)}
                </li>
              ))}
            </ul>
          )}
        </dd>
      </div>
    </dl>
  );
}
