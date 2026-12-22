import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { cellFromPort } from "./cell";

describe("the placeholder page", () => {
  it("names the EU cell and says the stack is a skeleton", () => {
    const html = renderToStaticMarkup(<App cell={cellFromPort("8080")} />);
    expect(html).toContain("EU cell");
    expect(html).toContain('data-cell="eu"');
    expect(html).toContain("This stack is a skeleton");
  });

  it("names the US cell", () => {
    const html = renderToStaticMarkup(<App cell={cellFromPort("8081")} />);
    expect(html).toContain("US cell");
    expect(html).not.toContain("EU cell");
  });

  it("does not claim a cell on an unknown address", () => {
    const html = renderToStaticMarkup(<App cell={cellFromPort("9999")} />);
    expect(html).toContain('data-cell="unknown"');
    expect(html).not.toContain("EU cell");
    expect(html).not.toContain("US cell");
  });
});
