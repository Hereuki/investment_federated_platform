import { describe, expect, it } from "vitest";
import { cellFromPort } from "./cell";

describe("cellFromPort", () => {
  it("knows the EU portal port", () => {
    expect(cellFromPort("8080")).toEqual({ cell: "eu", region: "EU", label: "EU cell" });
  });

  it("knows the US portal port", () => {
    expect(cellFromPort(8081)?.cell).toBe("us");
    expect(cellFromPort("8081")?.region).toBe("US");
  });

  it("refuses to guess for any other port", () => {
    expect(cellFromPort("8082")).toBeNull();
    expect(cellFromPort("5173")).toBeNull();
    expect(cellFromPort("")).toBeNull();
    expect(cellFromPort(null)).toBeNull();
    expect(cellFromPort(undefined)).toBeNull();
    expect(cellFromPort("toString")).toBeNull();
  });
});
