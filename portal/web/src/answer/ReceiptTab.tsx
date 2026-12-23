// The Receipt tab (web.md 5.4): the audit reference (with a copy button), which model
// answered and where it ran, the plan mode, the operations used, the versions and the builds.

import type { Receipt, ReceiptModel } from "../api/content";
import { CopyButton } from "../components/CopyButton";
import { buildWords } from "./TimeTab";

export function modelWords(model: ReceiptModel): string {
  const name = model.name ?? model.engine ?? "unnamed";
  if (model.route === "hosted") return `Hosted model ${name}, ran outside the cell`;
  return `Local model ${name}, ran in the ${model.ran_in ?? "cell"}`;
}

const VERSION_NAMES: [string, string][] = [
  ["contract", "Contract"],
  ["ontology", "Ontology"],
  ["mapping", "Mapping"],
  ["policy", "Policy"],
  ["release", "Release"],
];

export function ReceiptTab({ receipt }: { receipt: Receipt }) {
  return (
    <dl className="receipt">
      <div>
        <dt>Audit reference</dt>
        <dd>
          <code>{receipt.audit_ref}</code> <CopyButton value={receipt.audit_ref} />
        </dd>
      </div>
      <div>
        <dt>Model</dt>
        <dd>{modelWords(receipt.model)}</dd>
      </div>
      {receipt.model.plan_mode && (
        <div>
          <dt>Plan mode</dt>
          <dd>{receipt.model.plan_mode}</dd>
        </div>
      )}
      <div>
        <dt>Operations</dt>
        <dd>
          {receipt.operations.length === 0 ? (
            "none"
          ) : (
            <ul>
              {receipt.operations.map((op, i) => (
                <li key={`${op.name}-${i}`}>
                  {op.name}
                  {op.template_version ? `, template version ${op.template_version}` : ""}
                </li>
              ))}
            </ul>
          )}
        </dd>
      </div>
      {VERSION_NAMES.filter(([key]) => receipt.versions[key]).map(([key, label]) => (
        <div key={key}>
          <dt>{label}</dt>
          <dd>
            <code>{receipt.versions[key]}</code>
          </dd>
        </div>
      ))}
      <div>
        <dt>Builds</dt>
        <dd>
          {receipt.builds.length === 0 ? (
            "none"
          ) : (
            <ul>
              {receipt.builds.map((b, i) => (
                <li key={b.build_id ?? i}>
                  {b.build_id && <code>{b.build_id}</code>} {buildWords(b)}
                </li>
              ))}
            </ul>
          )}
        </dd>
      </div>
    </dl>
  );
}
