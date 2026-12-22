# Test plan - xregion-broker

| | |
|---|---|
| Element | `xregion-broker`: the only component with a path to both cells. It relays requests for **totals** between cells (decision Q4) |
| Folder | `services/xregion-broker/` |
| Design | sections 2.1, 7.2 (`<cell>-xr`: the broker, and each cell's `ask-service`, `session-service`, `query-api` and `xregion-query`), 7.8, 14 (row `ask-service` -> `xregion-broker`); risk 13 |
| Enforcement | none of its own: the aggregate-only rule is enforced by each cell's own query API (EP3) and gateway (EP4) |

This slice is built late and only after a written threat-model review*. The cases below are the checks that
review must keep or sharpen.

## What it must do

1. Take, from the home cell's `ask-service` (never from an agent), the person's token exchanged for the other
   cell and the request for an aggregate operation.
2. Obtain a session from the **other** cell's own session service; that session's purpose allows aggregate
   templates only.
3. Call the other cell's query API with that session and relay back the signed envelope of totals.
4. Keep the other cell's session token inside itself: it never travels to the home cell.
5. Hold nothing after the request (links in memory only); store no data.

## What it must refuse

- A request from an agent or from anything but `ask-service`.
- A request for a template that is not flagged aggregate - the refusal must come from the other cell's query
  API even if the broker lets it through.
- A total over a group smaller than the minimum group size set in the contract.
- More queries than the per-person query budget allows (repeated totals with slightly different filters can
  isolate one record).
- Passing on any envelope that the other cell did not sign or did not flag aggregate.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| XRB-01 | L1 | A valid aggregate request with fakes for both cells | The other cell's session is requested with purpose "aggregate"; the envelope is relayed unchanged; the session token is not in the reply | decision Q4 |
| XRB-02 | L1 | A request with an agent's assertion; with the portal's | Refused | fix A2 spirit, design 7.8 |
| XRB-03 | L4 | A person entitled in both cells asks "total exposure to sector S across EU and US" | One figure per cell and their sum; each cell's part cited with that cell's envelope; each cell audited the read in its own trail | decision Q4 |
| XRB-04 | L4 | The same person asks for a row-level operation across cells | Refused by the other cell's query API: "aggregate only" | decision Q4 |
| XRB-05 | L4 | A patched broker (test image) that forwards a row-level request anyway | Still refused by the other cell: the rule is not the broker's | risk 13 |
| XRB-06 | L4 | A total whose group has fewer members than the minimum | Refused "group too small" | design 7.8 |
| XRB-07 | L4 | Twenty totals with filters that differ by one member | Refused once the query budget is used up | review 2 cross-region finding |
| XRB-08 | L4 | A person entitled in the EU only picks a cross-region context | Not offered; forcing it is refused by the US session service | EP3 |
| XRB-09 | L4 | The home gateway receives an envelope signed by the other cell without the aggregate flag | Refused | EP4, design 7.8 |
| XRB-10 | L4 | The home gateway receives a flagged aggregate envelope signed by the other cell's published key | Accepted; route decided as for resident data of both cells (local model) | design 7.8, section 11 item 15 |
| XRB-11 | L4 | Search the home cell's stores, audit payloads and logs for US marker values after XRB-03 | None: only totals crossed | decision Q4 |
| XRB-12 | L4 | From the broker, resolve and connect to anything that is not a member of `eu-xr` or `us-xr` (the members are each cell's `ask-service`, session service, query API and `xregion-query`) | No route | design 7.2 |
| XRB-13 | L4 | Stop the broker; ask a single-cell question; ask a cross-region question | Single-cell works; cross-region is refused with a reason | design 2.1 |
| XRB-14 | L1 | Health endpoints; any unknown path | 200; 404 | conventions |

## Test data

- A demo person entitled to one mandate in each cell; one entitled in the EU only.
- An aggregate template in one contract with a minimum group size: `holding_totals`, with a weight band
  that has enough holdings (17) and one that has too few (3) in scope `m001` of each cell.
- US and EU marker values.

## How to run

```
docker compose build python-base
docker build --target test services/xregion-broker
LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests-eu -k xregion
```
