// Which model route the Ask screen shows before sending, and what the turn carries as
// `shown_model_routes` (web.md, section 7). The line and the list are computed from the
// same routes, so the request names exactly the routes the line named.

import type { Context } from "../api/generated/model";
import type { Lang } from "../i18n/lang";
import { modelRouteLinesFor } from "../text/modelRoute";

export type ShownRoute = "local" | "hosted";

export interface ModelRouteView {
  line: string;
  routes: ShownRoute[];
  /** false: no model is permitted; Send is disabled and nothing is sent. */
  permitted: boolean;
}

/** "automatic" or the id of one of the context's agents; the line in `lang`, English by default. */
export function modelRouteView(context: Context, agent: string, region: string, lang: Lang = "en"): ModelRouteView {
  const modelRouteLines = modelRouteLinesFor(lang);
  let routes: string[];
  let engine: string | null = null;
  if (agent === "automatic") {
    routes = context.automatic_model_routes;
    const local = context.agents.filter((a) => a.model_route.route === "local");
    // The stand-in line only when every local agent runs on the stand-in model.
    if (local.length > 0 && local.every((a) => a.model_route.engine === "stub")) engine = "stub";
  } else {
    const chosen = context.agents.find((a) => a.agent === agent);
    routes = chosen ? [chosen.model_route.route] : [];
    engine = chosen?.model_route.engine ?? null;
  }
  const shown = [...new Set(routes.filter((r): r is ShownRoute => r === "local" || r === "hosted"))].sort();
  if (shown.length === 0) return { line: modelRouteLines.none(), routes: [], permitted: false };
  if (shown.length === 2) return { line: modelRouteLines.both(region), routes: shown, permitted: true };
  if (shown[0] === "hosted") return { line: modelRouteLines.hosted(), routes: shown, permitted: true };
  const line = engine === "stub" ? modelRouteLines.localStub(region) : modelRouteLines.localLlama(region);
  return { line, routes: shown, permitted: true };
}
