# Probe: can stock Orbital hold these rules itself?

11 Dec 2026, `orbitalhq/orbital:next-3184309825` (built that morning), the spike's own instance on 127.0.0.1:9622,
sign-in off. A stub (`stub.py`, port 9624) stood in for GitHub, the read-only copy, a job ledger and a payments tool,
and logged every request it received. Each query was sent to `/api/taxiql` with a `clientQueryId`.
`probe-1.taxi` is the schema for P1 to P7, `probe-2.taxi` for L1 to L4 and S1 to S4. The probe files were removed
from the workspace afterwards.

Short answer: yes for all three rules. The first version of this spike had a Python gate make these decisions
because it ran on a 9 October image (`next-jammy`), from before policies against services and operations existed
(they arrived on 24 Nov 2026).

| # | What was asked | What Orbital did | What the stub received |
| --- | --- | --- | --- |
| P1a | Read from GitHub; policy on the operation says `budget.remaining > 100`; 150 left | 200, GitHub's answer | budget, then the GitHub read |
| P1b, P1d | Same, 50 left | 200, **the copy's answer**. GitHub was not called | budget, then the copy read |
| P1c | Same, 50 left, query pinned to GitHub with `using { }` | 200 with `text: null` | budget only |
| P2a, P2b | Both sources return the **same** type | 500 "Ambiguous query ... multiple operations were matched", whether or not the policy refuses one of them | nothing |
| P5 | GitHub answers 429, no policy involved | 500 carrying the 429. No fallback | the GitHub read |
| P4, P6 | A write; policy on the operation says the ledger must not show the request as done | First call 200 and the POST is sent. Second call **403 "Not authorized to call Tools::pay. It was blocked by the policy probe.PayOnce."** and no POST | ledger lookup, then the POST (first call only) |
| P6b | The same policy with `throw(concat('Already done by ', ...))` | The same 403 text. The thrown message is not passed back | ledger lookup |
| P7 | The read as a saved query endpoint, `GET /api/q/probe/pr/7` | 200, with `x-vyne-query-id` and `x-vyne-client-query-id` headers | budget, then the read |
| P7b | The write as a saved query endpoint, `POST /api/q/probe/pay` with a `@RequestBody` | **No answer in 25 s**, nothing sent, and the query stayed in `/api/query/active` as running. Two of three were cancelled with `DELETE /api/query/active/<id>`; the third cancel timed out | nothing |
| L1 | Policy with two inputs, `when { demand.hoursSeen == 0 -> false  else -> budget.remaining > demand.busiestHour * 1.1 }`; no hours seen | the copy's answer | budget, demand, (another same-shaped operation, see below), the copy |
| L2 to L4 | Same; busiest hour 100; 150, 110 and 111 calls left | GitHub, the copy, GitHub (the line is at 110) | budget, demand, then the source |
| S1 to S4 | One policy against the whole `Tools` service, `write { claim.done == false }`; two different write operations | First write for a request runs. A second write for the same request is refused (403) **on either operation**. A different request runs | ledger lookup, then the POST when permitted |

What this means for the design:

- **Policy inputs are fetched by Orbital.** `budget`, `demand` and `claim` were not in the query. Orbital called the
  operation that returns each one, using the call's own arguments where an input was needed (the request's ref was a
  field inside the write's body).
- **The check runs before the call.** A refused read or write never reached the stub.
- **Fallback is by shape, not by name.** When the policy refuses the GitHub read, Orbital looks for another
  operation whose answer has the same fields, and uses it. It tries every such operation: in L1 and L3 it called a
  third same-shaped operation (which answered 429) before the copy. So the model the agents ask for must share its
  field types with the copy's model and with nothing else.
- **It does not choose between two operations that return the same named type** (P2), and it does not fall back when
  the first source fails (P5). Only a policy refusal starts the search.
- **Check and call are two steps.** Two simultaneous calls could both pass the check. The spike sends one call at a
  time.
- **`/api/policies`** lists each deployed policy with its target and source text, so a run can record the rule it
  ran under.
