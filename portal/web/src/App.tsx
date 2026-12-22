import type { CellInfo } from "./cell";

interface AppProps {
  cell: CellInfo | null;
}

/** The placeholder page of the skeleton. It names the cell and says what is missing. */
export function App({ cell }: AppProps) {
  return (
    <main className="page">
      <p className="tag">Skeleton</p>
      <h1>Investment federated platform</h1>
      {cell ? (
        <p className="cell" data-cell={cell.cell}>
          You are on the <strong>{cell.label}</strong> (region {cell.region}).
        </p>
      ) : (
        <p className="cell" data-cell="unknown">
          This address is not one of the two portal addresses. The EU portal is on port 8080 and
          the US portal is on port 8081.
        </p>
      )}
      <p>
        This stack is a skeleton. Every container starts and reports healthy, but the services
        behind this page are stand-ins: you cannot sign in or ask a question yet.
      </p>
      <p>The real pages arrive with the portal branch. Synthetic data only.</p>
    </main>
  );
}
