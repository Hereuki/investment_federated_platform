import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SignIn, localPath, refusalSentence } from "./App";
import { cellFromPort } from "./cell";

describe("the sign-in screen", () => {
  it("names the EU cell and links to the portal's sign-in", () => {
    const html = renderToStaticMarkup(<SignIn cell={cellFromPort("8080")} error={null} next="/ask" />);
    expect(html).toContain("EU cell");
    expect(html).toContain('data-cell="eu"');
    expect(html).toContain('href="/api/v1/auth/login?next=%2Fask"');
    expect(html).toContain("Demonstration: all data is synthetic");
  });

  it("shows the sentence of a sign-in error", () => {
    const html = renderToStaticMarkup(<SignIn cell={cellFromPort("8081")} error="sign_in_expired" next="/" />);
    expect(html).toContain("Signing in took too long. Start again.");
    expect(html).toContain("US cell");
  });

  it("keeps next on this site", () => {
    expect(localPath("/ask")).toBe("/ask");
    for (const bad of ["//evil.example", "https://evil.example", "/\\evil", null]) expect(localPath(bad)).toBe("/");
  });

  it("words a refusal by its code, else uses the message", () => {
    expect(refusalSentence("not_entitled", "x")).toBe("You do not hold this working context.");
    expect(refusalSentence("something_new", "The platform said no.")).toBe("The platform said no.");
  });
});
