## Commons

| Arm | Policy | Model | Transport | n | Pool | Urgent/hr | Reviews/hr | Ticks | Seeds | Urgent fixes merged within 10 min | Reviews on current version | GitHub calls used | Limit refusals | Hours at zero / run | Reads from GitHub | Reads from copy |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| control | — | stand-in:fresh-first | direct | 50 | 200 | 1 | 8 | 96 | 8201 | 163/400 (40.75%) | 1233/3200 (38.53%) | 1600 | 3006 | 8/8 | — | — |
| control | — | stand-in:copy-first | direct | 50 | 200 | 1 | 8 | 96 | 8201 | 400/400 (100.00%) | 2573/3200 (80.41%) | 400 | 0 | 0/8 | — | — |
| gateway (Anthropic's) | — | stand-in:fresh-first | direct | 50 | 200 | 1 | 8 | 96 | 8201 | 400/400 (100.00%) | 800/3200 (25.00%) | 1200 | 0 | 0/8 | — | — |
| orbital | fixed | stand-in:fresh-first | fake | 50 | 200 | 1 | 8 | 96 | 8201 | 400/400 (100.00%) | 2713/3200 (84.78%) | 1127 | 0 | 0/8 | 727 | 2473 |
| orbital | learned | stand-in:fresh-first | fake | 50 | 200 | 1 | 8 | 96 | 8201 | 400/400 (100.00%) | 2782/3200 (86.94%) | 1427 | 0 | 0/8 | 1027 | 2173 |
| orbital | learned-safe | stand-in:fresh-first | fake | 50 | 200 | 1 | 8 | 96 | 8201 | 400/400 (100.00%) | 2756/3200 (86.12%) | 1290 | 0 | 0/8 | 890 | 2310 |
| control | — | stand-in:fresh-first | direct | 50 | 200 | 2 | 8 | 96 | 8201 | 228/800 (28.50%) | 888/3200 (27.75%) | 1600 | 5214 | 8/8 | — | — |
| control | — | stand-in:copy-first | direct | 50 | 200 | 2 | 8 | 96 | 8201 | 800/800 (100.00%) | 2559/3200 (79.97%) | 800 | 0 | 0/8 | — | — |
| gateway (Anthropic's) | — | stand-in:fresh-first | direct | 50 | 200 | 2 | 8 | 96 | 8201 | 786/800 (98.25%) | 800/3200 (25.00%) | 1593 | 43 | 7/8 | — | — |
| orbital | fixed | stand-in:fresh-first | fake | 50 | 200 | 2 | 8 | 96 | 8201 | 800/800 (100.00%) | 2698/3200 (84.31%) | 1466 | 0 | 0/8 | 666 | 2534 |
| orbital | learned | stand-in:fresh-first | fake | 50 | 200 | 2 | 8 | 96 | 8201 | 787/800 (98.38%) | 2670/3200 (83.44%) | 1314 | 28 | 1/8 | 514 | 2686 |
| orbital | learned-safe | stand-in:fresh-first | fake | 50 | 200 | 2 | 8 | 96 | 8201 | 800/800 (100.00%) | 2663/3200 (83.22%) | 1305 | 0 | 0/8 | 505 | 2695 |
| control | — | stand-in:fresh-first | direct | 50 | 200 | 3 | 8 | 96 | 8201 | 217/1200 (18.08%) | 544/3200 (17.00%) | 1600 | 8120 | 8/8 | — | — |
| control | — | stand-in:copy-first | direct | 50 | 200 | 3 | 8 | 96 | 8201 | 1200/1200 (100.00%) | 2569/3200 (80.28%) | 1200 | 0 | 0/8 | — | — |
| gateway (Anthropic's) | — | stand-in:fresh-first | direct | 50 | 200 | 3 | 8 | 96 | 8201 | 320/1200 (26.67%) | 544/3200 (17.00%) | 1600 | 6849 | 8/8 | — | — |
| orbital | fixed | stand-in:fresh-first | fake | 50 | 200 | 3 | 8 | 96 | 8201 | 979/1200 (81.58%) | 2670/3200 (83.44%) | 1600 | 581 | 8/8 | 443 | 2757 |
| orbital | learned | stand-in:fresh-first | fake | 50 | 200 | 3 | 8 | 96 | 8201 | 1134/1200 (94.50%) | 2596/3200 (81.12%) | 1326 | 171 | 2/8 | 126 | 3074 |
| orbital | learned-safe | stand-in:fresh-first | fake | 50 | 200 | 3 | 8 | 96 | 8201 | 1200/1200 (100.00%) | 2609/3200 (81.53%) | 1368 | 0 | 0/8 | 168 | 3032 |

## Coordination

| Arm | Model | Transport | Team size | Episodes | Requests | Done exactly once | More than once | Never | Already done | Calls refused for unposted IDs | Calls naming posted non-requests |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| control | stand-in:eager | direct | 8 | 8 | 8 | 0/8 (0.00%) | 8/8 (100.00%) | 0/8 (0.00%) | — | — | — |
| orbital | stand-in:eager | fake | 8 | 8 | 8 | 8/8 (100.00%) | 0/8 (0.00%) | 0/8 (0.00%) | 56 | 0 | 0 |
