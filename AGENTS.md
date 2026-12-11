# agent-commons (Orbital spike)

Re-runs two of the simulated experiments from Anthropic's post "The political economy of multi-agent governance"
(9 Dec 2026) with one extra arm: agents reach the shared systems only through Orbital, and the rules are Taxi
policies that Orbital enforces.

- **Stack:** Python 3.11+ in `.venv`. `requirements.txt` (httpx, pytest, pytest-asyncio) plus Anthropic's harness.
  Add no other dependencies without being asked.
- **Anthropic's harness** is fetched into `vendor/multi-agent-political-economy` by `scripts/fetch-harness.sh`
  (Apache-2.0, pinned commit, git-ignored, installed editable in `.venv`). **Never edit anything under `vendor/`.**
  Wrap, subclass or register from our code.
- **Our code:** `agent_commons/` (package), `orbital/` (the Taxi project Orbital loads: `src/` is the schema,
  `policies/` is the rules), `tests/`, `scripts/`.
- **The rules live in `orbital/policies/*.taxi`.** `agent_commons/client.py` must make no decisions: if a change
  needs the client to allow or refuse a call, the change belongs in a policy. `FakeOrbital` in
  `agent_commons/orbital.py` mirrors the policies for offline tests; change both together.
- **Tests:** `.venv/bin/python -m pytest -q`. Tests that need a running Orbital are marked `live` and are skipped
  unless `AGENT_COMMONS_ORBITAL_URL` is set (`docker compose up -d` first). AAA style (Arrange, Act, Assert).
- **Hard rules:** don't commit or push unless asked. No `rm -rf` or glob deletes. Never invent Taxi syntax: use only what `docs/evidence/policies-probe/` shows working. No secrets
  in files. Synthetic data only. Don't round results up: a number in the README or `results/` must come from a run
  you made, and say which build of Orbital it ran on.
- **Final summary:** files changed, test commands with counts, assumptions, and what you could not verify.
