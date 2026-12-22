// Which cell does this page belong to?
//
// The front door serves the same files on two fixed ports (topology.yaml):
// 8080 is the EU portal, 8081 is the US portal. Until the portal's API exists,
// the port is the only thing that tells the page where it is.

export type Cell = "eu" | "us";

export interface CellInfo {
  cell: Cell;
  region: "EU" | "US";
  label: string;
}

const CELL_BY_PORT: ReadonlyMap<string, CellInfo> = new Map<string, CellInfo>([
  ["8080", { cell: "eu", region: "EU", label: "EU cell" }],
  ["8081", { cell: "us", region: "US", label: "US cell" }],
]);

/** The cell for a port of the front door, or null for any other port. */
export function cellFromPort(port: string | number | null | undefined): CellInfo | null {
  if (port === null || port === undefined) {
    return null;
  }
  return CELL_BY_PORT.get(String(port)) ?? null;
}
