// The refusal notice (web.md 6, branch 38): a title for the kind of refusal, the platform's
// sentence word for word, the reference with a copy button, at most one action as a button.

import { fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { render } from "../test/render";
import { REFUSAL_TITLES, REFUSALS, refusalTitle, type RefusalAction } from "../text/refusals";
import { RefusalPanel } from "./RefusalPanel";

describe("the refusal notice (branch 38)", () => {
  it("shows the title, the sentence of the table, the reference with its copy button and the action", () => {
    const onAction = vi.fn<(action: RefusalAction) => void>();
    render(<RefusalPanel code="not_entitled" message="ignored" auditRef="evt_0123" onAction={onAction} />);
    const notice = screen.getByRole("alert");
    expect(notice.getAttribute("data-code")).toBe("not_entitled");
    expect(notice.querySelector(".refusal-title")?.textContent).toBe("Not allowed here");
    expect(notice.querySelector(".refusal-sentence")?.textContent).toBe(REFUSALS.not_entitled.sentence);
    expect(within(notice).getByText("evt_0123").tagName).toBe("CODE");
    expect(within(notice).getByRole("button", { name: "Copy evt_0123" })).toBeTruthy();
    fireEvent.click(within(notice).getByRole("button", { name: "Choose another context" }));
    expect(onAction).toHaveBeenCalledWith("choose_context");
    // exactly one action, and the message of a known code is never shown
    expect(within(notice).getAllByRole("button").map((b) => b.getAttribute("aria-label") ?? b.textContent)).toEqual([
      "Copy evt_0123",
      "Choose another context",
    ]);
    expect(notice.textContent).not.toContain("ignored");
  });

  it("has no reference line without a reference and no button without an action or a handler", () => {
    render(<RefusalPanel code="build_unavailable" message="m" auditRef={null} />);
    const notice = screen.getByRole("alert");
    expect(notice.querySelector(".refusal-ref")).toBeNull();
    expect(within(notice).queryByRole("button")).toBeNull();
    expect(notice.querySelector(".refusal-title")?.textContent).toBe("Not available right now");
  });

  it("an unknown code shows its message and code under the general title", () => {
    render(<RefusalPanel code="brand_new_code" message="Something new." auditRef={null} />);
    const notice = screen.getByRole("alert");
    expect(notice.querySelector(".refusal-sentence")?.textContent).toBe("Something new. (code: brand_new_code)");
    expect(notice.querySelector(".refusal-title")?.textContent).toBe(REFUSAL_TITLES.other);
  });

  it("gives every code of the table a title, and the expected one for each kind", () => {
    for (const code of Object.keys(REFUSALS)) expect(Object.values(REFUSAL_TITLES)).toContain(refusalTitle(code));
    expect(refusalTitle("policy_denied")).toBe(REFUSAL_TITLES.access);
    expect(refusalTitle("no_build_for_time_pair")).toBe(REFUSAL_TITLES.view);
    expect(refusalTitle("too_many_turns")).toBe(REFUSAL_TITLES.unavailable);
    expect(refusalTitle("session_state_unavailable")).toBe(REFUSAL_TITLES.unavailable);
    expect(refusalTitle("model_route_not_shown")).toBe(REFUSAL_TITLES.request);
    expect(refusalTitle("run_failed")).toBe(REFUSAL_TITLES.stopped);
    expect(refusalTitle("cancelled")).toBe(REFUSAL_TITLES.cancelled);
    expect(refusalTitle("fresh_sign_in_required")).toBe(REFUSAL_TITLES.signIn);
  });
});
