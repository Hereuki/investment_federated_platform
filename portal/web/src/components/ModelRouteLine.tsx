// The model route line (web.md 7): where a question would go, before it is sent. Never hidden,
// shortened or put behind a click. Branch 38: with an icon (lock: inside the cell; cloud: the
// hosted model; a barred circle: no model permitted); the sentence is the same.

import type { ModelRouteView } from "../lib/modelRoute";
import { IconBlock, IconCloud, IconLock } from "../theme/icons";

/** The model route line (web.md 7) with an icon for where the question goes. */
export function ModelRouteLine({ route }: { route: ModelRouteView }) {
  const where = !route.permitted ? "none" : route.routes.includes("hosted") ? "hosted" : "local";
  return (
    <p className="model-route" data-permitted={route.permitted} data-where={where}>
      {where === "none" ? <IconBlock size={16} /> : where === "hosted" ? <IconCloud size={16} /> : <IconLock size={16} />}
      {route.line}
    </p>
  );
}
