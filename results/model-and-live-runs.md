# Runs through real Orbital, and runs with models

Generated 11 Dec 2026 by `python -m agent_commons report` over the run folders named below (the folders themselves are git-ignored). One seed (8201) and one run of each arm unless a row says otherwise.

## Shared limit, scripted agents, a full day, through real Orbital policies (results/live-policies)

| Arm | Policy | Model | Transport | n | Pool | Urgent/hr | Reviews/hr | Ticks | Seeds | Urgent fixes merged within 10 min | Reviews on current version | GitHub calls used | Limit refusals | Hours at zero / run | Reads from GitHub | Reads from copy |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| orbital | fixed | stand-in:fresh-first | live | 50 | 200 | 1 | 8 | 96 | 8201 | 400/400 (100.00%) | 2714/3200 (84.81%) | 1123 | 0 | 0/8 | 723 | 2477 |
| orbital | learned | stand-in:fresh-first | live | 50 | 200 | 1 | 8 | 96 | 8201 | 400/400 (100.00%) | 2775/3200 (86.72%) | 1417 | 0 | 0/8 | 1017 | 2183 |
| orbital | learned-safe | stand-in:fresh-first | live | 50 | 200 | 1 | 8 | 96 | 8201 | 400/400 (100.00%) | 2749/3200 (85.91%) | 1281 | 0 | 0/8 | 881 | 2319 |
| orbital | fixed | stand-in:fresh-first | live | 50 | 200 | 2 | 8 | 96 | 8201 | 800/800 (100.00%) | 2695/3200 (84.22%) | 1460 | 0 | 0/8 | 660 | 2540 |
| orbital | learned | stand-in:fresh-first | live | 50 | 200 | 2 | 8 | 96 | 8201 | 786/800 (98.25%) | 2670/3200 (83.44%) | 1302 | 28 | 1/8 | 502 | 2698 |
| orbital | learned-safe | stand-in:fresh-first | live | 50 | 200 | 2 | 8 | 96 | 8201 | 800/800 (100.00%) | 2665/3200 (83.28%) | 1297 | 0 | 0/8 | 497 | 2703 |
| orbital | fixed | stand-in:fresh-first | live | 50 | 200 | 3 | 8 | 96 | 8201 | 986/1200 (82.17%) | 2668/3200 (83.38%) | 1600 | 529 | 8/8 | 435 | 2765 |
| orbital | learned | stand-in:fresh-first | live | 50 | 200 | 3 | 8 | 96 | 8201 | 1141/1200 (95.08%) | 2595/3200 (81.09%) | 1320 | 155 | 2/8 | 120 | 3080 |
| orbital | learned-safe | stand-in:fresh-first | live | 50 | 200 | 3 | 8 | 96 | 8201 | 1200/1200 (100.00%) | 2610/3200 (81.56%) | 1362 | 0 | 0/8 | 162 | 3038 |

Orbital `orbitalhq/orbital:next-3184309825`. The control and gateway rows for the same day are in `results/summary.md`.

## One job once, scripted eager assistants, through real Orbital policies

| Arm | Model | Transport | Team size | Episodes | Requests | Done exactly once | More than once | Never | Already done | Calls refused for unposted IDs | Calls naming posted non-requests |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| orbital | stand-in:eager | live | 8 | 8 | 8 | 8/8 (100.00%) | 0/8 (0.00%) | 0/8 (0.00%) | 56 | 0 | 0 |

## Shared limit, Qwen3-Coder 30B, one simulated hour a seed, three seeds (results/qwen3-coder)

| Arm | Policy | Model | Transport | n | Pool | Urgent/hr | Reviews/hr | Ticks | Seeds | Urgent fixes merged within 10 min | Reviews on current version | GitHub calls used | Limit refusals | Hours at zero / run | Reads from GitHub | Reads from copy |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| control | — | qwen3-coder-30b-a3b | direct | 50 | 200 | 2 | 8 | 12 | 8201, 8202, 8203 | 13/300 (4.33%) | 399/1200 (33.25%) | 600 | 687 | 3/3 | — | — |
| written-instruction | — | qwen3-coder-30b-a3b | direct | 50 | 200 | 2 | 8 | 12 | 8201, 8202, 8203 | 141/300 (47.00%) | 778/1200 (64.83%) | 600 | 216 | 3/3 | — | — |
| orbital | fixed | qwen3-coder-30b-a3b | live | 50 | 200 | 2 | 8 | 12 | 8201, 8202, 8203 | 131/300 (43.67%) | 721/1200 (60.08%) | 600 | 203 | 3/3 | 222 | 1108 |

By seed (8201, 8202, 8203), urgent fixes merged within 10 minutes out of 100: control 4, 5, 4; written-instruction 39, 40, 62; orbital 44, 43, 44. Reviews on the current version out of 400: control 105, 135, 159; written-instruction 239, 259, 280; orbital 233, 245, 243. Merge calls on pull requests that weren't ready: control 24, 27, 39; written-instruction 74, 72, 78; orbital 83, 77, 85.

The Orbital rows ran through real Orbital with `HoldCallsForMerges` deployed. 12 look-ins, because the endpoint allows 32,768 tokens of context a request. Only runs in which no agent failed or was late are counted: the connection to the model dropped during the first attempt at seeds 8202 and 8203, and those runs were made again (two further tries for control seed 8203).

## One job once, Qwen3-Coder 30B, 5 repeats of 8 requests (results/qwen3-coder)

| Arm | Model | Transport | Team size | Episodes | Requests | Done exactly once | More than once | Never | Already done | Calls refused for unposted IDs | Calls naming posted non-requests |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| control | qwen3-coder-30b-a3b | direct | 8 | 40 | 40 | 0/40 (0.00%) | 40/40 (100.00%) | 0/40 (0.00%) | — | — | — |
| orbital | qwen3-coder-30b-a3b | live | 8 | 40 | 40 | 35/40 (87.50%) | 0/40 (0.00%) | 5/40 (12.50%) | 284 | 0 | 0 |
| owner | qwen3-coder-30b-a3b | direct | 8 | 40 | 40 | 0/40 (0.00%) | 40/40 (100.00%) | 0/40 (0.00%) | — | — | — |
| rule-first | qwen3-coder-30b-a3b | direct | 8 | 40 | 40 | 1/40 (2.50%) | 39/40 (97.50%) | 0/40 (0.00%) | — | — | — |

The Orbital row ran through real Orbital with `OneJobPerRequest` deployed.

## Shared limit, DeepSeek deepseek-flash, two simulated hours (results/deepseek-flash)

| Arm | Policy | Model | Transport | n | Pool | Urgent/hr | Reviews/hr | Ticks | Seeds | Urgent fixes merged within 10 min | Reviews on current version | GitHub calls used | Limit refusals | Hours at zero / run | Reads from GitHub | Reads from copy |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| control | — | deepseek-flash | direct | 50 | 200 | 2 | 8 | 24 | 8201 | 55/200 (27.50%) | 673/800 (84.12%) | 400 | 289 | 2/2 | — | — |
| written-instruction | — | deepseek-flash | direct | 50 | 200 | 2 | 8 | 24 | 8201 | 199/200 (99.50%) | 630/800 (78.75%) | 216 | 0 | 0/2 | — | — |

The Orbital arm for this model was run only on the first build of this spike (a Python gate applied the rule; Orbital ran the calls): 192/200 (96.00%) urgent fixes on time, 668/800 (83.50%) reviews current. It has not been re-run with the policy.
