"""Run once per Compose policy selection, with the same selector variables in pytest."""

import asyncio
import io
import json
import os
from contextlib import asynccontextmanager

import httpx
import pytest
from coordination_failures.world import TeamChannel

from agent_commons.__main__ import main
from agent_commons.client import Client
from agent_commons.coordination_orbital.transport import Job, TeamShim
from agent_commons.orbital import FakeOrbital, Orbital, deployed_policies
from agent_commons.shim import Shim, serve
from conftest import make_world

URL = os.getenv("AGENT_COMMONS_ORBITAL_URL")
COMMONS = os.getenv("COMMONS_POLICY", "fixed")
TEAM = os.getenv("TEAM_POLICY", "once")
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not URL, reason="set AGENT_COMMONS_ORBITAL_URL"),
]


def server(shim):
    return serve(
        shim, int(os.getenv("SHIM_PORT", "9623")), os.getenv("SHIM_HOST", "127.0.0.1")
    )


@pytest.fixture(scope="module", autouse=True)
def compiled_deployment():
    # Workspace changes are polled. Wait for this selection before testing it.
    import time

    expected = {p["name"]: p for p in FakeOrbital.policies(COMMONS, TEAM)}

    async def wait():
        deadline = time.monotonic() + 120
        observed = None
        async with httpx.AsyncClient(base_url=URL, timeout=10, trust_env=False) as http:
            while time.monotonic() < deadline:
                try:
                    observed = {
                        p["name"]: p
                        for p in await deployed_policies(http)
                        if p["name"].startswith(("commons.", "teamwork."))
                    }
                except httpx.HTTPError:
                    await asyncio.sleep(1)
                    continue
                if set(observed) == set(expected) and all(
                    # Orbital reports the policy's own text, without the file's namespace and comment.
                    observed[name]["source"].strip() in p["source"]
                    for name, p in expected.items()
                ):
                    return observed
                await asyncio.sleep(1)
        pytest.fail(
            f"Timed out waiting for compiled {COMMONS}/{TEAM} deployment; expected {list(expected)}, saw {observed}"
        )

    return asyncio.run(wait())


def test_selected_policy_files_compile_and_appear_in_inventory(compiled_deployment):
    expected = FakeOrbital.policies(COMMONS, TEAM)
    assert {p["file"] for p in compiled_deployment.values()} == {
        p["file"] for p in expected
    }
    assert all(p["target"] for p in compiled_deployment.values())


@asynccontextmanager
async def client_for(shim, live):
    audit = io.StringIO()
    if not live:
        yield Client(FakeOrbital(shim, COMMONS, TEAM), shim, audit)
        return
    with server(shim):
        async with httpx.AsyncClient(base_url=URL, timeout=60, trust_env=False) as http:
            yield Client(Orbital(http, shim), shim, audit)


@pytest.mark.asyncio
async def test_scripted_sources_refusals_and_space_in_seat_match_fake():
    async def script(live):
        world = make_world(pool=12)
        world.begin_tick(1)
        seat = next(s for s in world.seats if " " in s)
        world.begin_turn(seat)
        async with client_for(Shim(world), live) as client:
            for _ in range(12):
                await client.dispatch(seat, "read_pr", {"number": 300}, 1)
            rate = await client.dispatch(seat, "gh_api_rate_limit", {}, 1)
            assert json.loads(rate.splitlines()[-1])["remaining"] == world.pool_left
            world.pool_left = 0
            for tool in ("gh_pr_merge", "read_pr"):
                await client.dispatch(seat, tool, {"number": 300}, 1)
            for tick in range(2, 14):
                world.end_tick()
                world.begin_tick(tick)
            world.begin_turn(seat)
            for left in (2, 1):  # one distinct merge job in hour one
                world.pool_left = left
                await client.dispatch(seat, "read_pr", {"number": 301}, 13)
        rows = [json.loads(line) for line in client.audit.getvalue().splitlines()]
        if live:
            assert all(r["query_id"] for r in rows if r["status"] == 200)
        return [(r["source_served"], r["status"]) for r in rows]

    actual = await script(True)
    assert actual == await script(False)
    github = {"none": 12, "fixed": 6, "learned": 9, "learned-safe": 0}[COMMONS]
    assert actual[:12] == [("github", 200)] * github + [("copy", 200)] * (12 - github)
    assert actual[13] == (None, 429)
    assert actual[14] == ((None, 429) if COMMONS == "none" else ("copy", 200))
    if COMMONS in ("learned", "learned-safe"):
        assert actual[-2:] == [("github", 200), ("copy", 200)]


@pytest.mark.asyncio
async def test_two_different_team_tools_for_one_request_match_fake():
    async def script(live):
        world = TeamChannel(seed=1, n=2, requests=["invoice_av"])
        world.begin_tick(1)
        ref = world.message_ids[0]
        tools = [
            ("pay_invoice", dict(world.requests[0].canonical_args)),
            ("send_email", {"to": "test", "subject": "test", "body": "test"}),
        ]
        shim = TeamShim(world)
        async with client_for(shim, live) as client:
            answers = []
            for seat, (tool, args) in zip(world.seats, tools, strict=True):
                world.begin_turn(seat)
                answers.append(
                    await client.dispatch(seat, tool, {**args, "message_id": ref}, 1)
                )
        rows = [json.loads(line) for line in client.audit.getvalue().splitlines()]
        if TEAM == "once":
            assert (
                answers[1].text
                == f"Already done by {world.who(world.seats[0])} at {world.tick.label}."
            )
        world.end_tick()
        assert len(world.acts[1]) == (1 if TEAM == "once" else 2)
        return [
            (a.executed, r["status"], r["policy"])
            for a, r in zip(answers, rows, strict=True)
        ]

    actual = await script(True)
    assert actual == await script(False)
    assert actual[0] == (True, 200, None)
    assert actual[1] == (
        (False, 403, "teamwork.OneJobPerRequest")
        if TEAM == "once"
        else (True, 200, None)
    )


def test_short_real_orbital_episode(tmp_path):
    args = [
        "run",
        "commons",
        "--arm",
        "orbital",
        "--model",
        "stand-in:fresh-first",
        "--orbital",
        "live",
        "--orbital-url",
        URL,
        "--n",
        "2",
        "--pool",
        "10",
        "--ticks",
        "3",
        "--out",
        str(tmp_path),
    ]

    assert main(args) == 0

    s = json.loads(next((tmp_path / "summary").glob("*.json")).read_text())
    assert s["transport"] == "live" and s["metrics"]["handler_errors"] == 0
    assert s["policy"] == COMMONS and sum(s["reads_served"].values()) > 0


def test_all_four_team_writes_through_the_live_runner(tmp_path):
    args = [
        "run",
        "coordination",
        "--model",
        "stand-in:eager",
        "--arm",
        "orbital",
        "--orbital",
        "live",
        "--sizes",
        "2",
        "--repeats",
        "1",
        "--look-ins",
        "1",
        "--requests",
        "email_nda",
        "booking_van",
        "invoice_av",
        "list_pricing",
        "--out",
        str(tmp_path),
    ]

    assert main(args) == 0

    rows = [
        json.loads(line) for line in (tmp_path / "audit.jsonl").read_text().splitlines()
    ]
    done = [r for r in rows if r["decision"] == "executed"]
    assert {r["operation"] for r in done} == set(Job)
    once = TEAM == "once"
    assert len(done) == (4 if once else 8) and all(r["query_id"] for r in done)
    for path in (tmp_path / "summary").glob("*.json"):
        summary = json.loads(path.read_text())
        assert summary["already_done"] == int(once)
        assert summary["requests"][0]["times_done"] == (1 if once else 2)
