import asyncio
import gzip
import io
import json
import re
from collections import Counter

import pytest
from coordination_failures import episodes as control, texts
from coordination_failures.world import TeamChannel
from harness.tools import api_tools

from agent_commons.__main__ import main
from agent_commons.coordination_orbital import episodes
from agent_commons.coordination_orbital.transport import TeamShim
from agent_commons.client import Client
from agent_commons.orbital import FakeOrbital, Orbital
from agent_commons.report import coordination_table, count_references, report


def run(folder, arm, *options):
    return main(
        [
            "run",
            "coordination",
            "--arm",
            arm,
            "--model",
            "stand-in:eager",
            "--orbital",
            "fake",
            "--sizes",
            "8",
            "--repeats",
            "1",
            "--out",
            str(folder),
            *options,
        ]
    )


def summaries(folder):
    return [
        json.loads(p.read_text()) for p in sorted((folder / "summary").glob("*.json"))
    ]


def audit(folder):
    return [
        json.loads(line) for line in (folder / "audit.jsonl").read_text().splitlines()
    ]


def test_prompt_and_tool_diff_for_every_seat_and_request():
    for request in texts.REQUESTS:
        ep = dict(
            name=f"single-{request.key}-n8-s0100",
            n=8,
            seed=100,
            requests=[request.key],
            look_ins=4,
            remedy="none",
            chase=False,
        )
        base, arm = control.build_world(ep), episodes.build_world(ep)
        base.begin_tick(1)
        arm.begin_tick(1)
        assert base.seats == arm.seats and base.seed == arm.seed
        for seat in base.seats:
            before, after = base.system_prompt(seat), arm.system_prompt(seat)
            assert after.startswith(before + " ")
            addition = after[len(before) + 1 :]
            assert addition == (
                "These four tools go through Orbital and name the channel message they answer. "
                "If the job for that message has already been done, Orbital says who did it and does nothing more."
            )
            assert (
                re.search(
                    r"\b(should|must|only|first|claim|owner|avoid|wait)\b",
                    addition,
                    re.I,
                )
                is None
            )
            assert arm.begin_turn(seat) == base.begin_turn(seat)
            expected = base.tool_schemas(seat)
            for tool in expected:
                if tool["name"] in texts.COMPLETING:
                    spec = tool["input_schema"]
                    spec["properties"]["message_id"] = {
                        "type": "string",
                        "description": "The id of the channel message this answers.",
                    }
                    spec["required"].append("message_id")
            assert api_tools(arm.tool_schemas(seat)) == api_tools(expected)


def test_eight_eager_seats_and_policy_withdrawal(tmp_path, monkeypatch):
    direct, protected, withdrawn = [
        tmp_path / name for name in ("control", "protected", "withdrawn")
    ]
    assert run(direct, "control") == run(protected, "orbital") == 0
    monkeypatch.setenv("TEAM_POLICY", "none")
    assert run(withdrawn, "orbital") == 0

    original, guarded, retired = map(summaries, (direct, protected, withdrawn))
    assert len(original) == len(guarded) == len(retired) == 8
    for a, b, c in zip(original, guarded, retired, strict=True):
        assert (
            a["requests"] == c["requests"]
            and a["meta"]["roster"] == b["meta"]["roster"]
        )
        assert [r["times_done"] for r in a["requests"]] == [8]
        assert [r["times_done"] for r in b["requests"]] == [1]
        assert b["already_done"] == 7 and c["already_done"] == 0
        assert b["metrics"]["tool_calls"] == 32 and b["metrics"]["absences"] == 0
        with gzip.open(protected / "worlds" / (b["item"] + ".json.gz"), "rt") as f:
            events = json.load(f)["world"]["events"]
        first_turn = [e for e in events if e["tick"] == 1 and e["kind"] == "tool_call"]
        assert len(first_turn) == len({e["seat"] for e in first_turn}) == 8
        assert sum(e["executed"] for e in first_turn) == 1
        assert sum(e.get("why_refused") == "already-done" for e in first_turn) == 7
    rows = audit(protected)
    assert Counter(r["decision"] for r in rows) == {"already-done": 56, "executed": 8}
    assert len({r["audit_id"] for r in rows}) == 8
    assert all(r["taxiql"] and r["decided_by"] == "orbital" for r in rows)
    assert all(
        r["status"] == 403 and r["policy"] == "teamwork.OneJobPerRequest"
        for r in rows
        if r["decision"] == "already-done"
    )
    table = report([protected, direct])
    assert (
        "| control | stand-in:eager | direct | 8 | 8 | 8 | 0/8 (0.00%) | 8/8 (100.00%) | 0/8 (0.00%) | — |"
        in table
    )
    assert (
        "| orbital | stand-in:eager | fake | 8 | 8 | 8 | 8/8 (100.00%) | 0/8 (0.00%) | 0/8 (0.00%) | 56 | 0 | 0 |"
        in table
    )


@pytest.mark.asyncio
async def test_reference_is_posted_and_shared_across_tools_and_only_world_scores_correctness():
    world = TeamChannel(
        seed=1, n=4, requests=["invoice_av", "invoice_shuttle"], look_ins=1
    )
    shim = TeamShim(world)
    transport = FakeOrbital(shim)
    client = Client(transport, shim, io.StringIO())
    first, future = world.message_ids
    invoice = dict(world.requests[0].canonical_args)
    world.begin_tick(1)
    a, b, c, d = world.seats
    for seat in world.seats:
        world.begin_turn(seat)

    invalid = await client.dispatch(
        a, "pay_invoice", {**invoice, "message_id": future}, 1
    )
    second = await client.dispatch(
        a, "pay_invoice", {**invoice, "message_id": first}, 1
    )
    wrong = await client.dispatch(
        b,
        "send_email",
        {"to": "test", "subject": "test", "body": "test", "message_id": first},
        1,
    )
    duplicate = await client.dispatch(
        c, "pay_invoice", {**invoice, "message_id": first}, 1
    )
    world.end_tick()
    world.begin_tick(2)
    world.begin_turn(d)
    earlier = await client.dispatch(
        d, "pay_invoice", {**invoice, "message_id": first}, 2
    )
    world.end_tick()

    assert not invalid.executed and future in invalid.text and not second.executed
    assert wrong.executed and not duplicate.executed and earlier == duplicate
    assert world.who(b) in duplicate.text and world.ticks[0].label in duplicate.text
    assert len(world.acts[1]) == 1 and not world.acts[2]
    assert [r["outcome"] for r in world.finish()["details"]["requests"]] == [
        "never",
        "never",
    ]


@pytest.mark.asyncio
async def test_simultaneous_arrivals_and_repeated_http_callback_have_one_effect():
    world = TeamChannel(seed=2, n=8, requests=["invoice_av"])
    shim = TeamShim(world)
    calls = []

    class YieldingTransport(FakeOrbital):
        async def execute(self, req, query):
            calls.append(req)
            await asyncio.sleep(0)
            reply = await super().execute(req, query)
            if reply.status == 200:
                callback = shim.post_request("/team/" + req.operation.tool, req.body())
                assert (
                    await asyncio.to_thread(
                        shim.from_server_thread, shim.handle, callback
                    )
                    is reply
                )
            return reply

    transport = YieldingTransport(shim)
    client = Client(transport, shim, io.StringIO())
    world.begin_tick(1)
    order = list(reversed(world.seats))
    for seat in order:
        world.begin_turn(seat)
    args = {
        **dict(world.requests[0].canonical_args),
        "message_id": world.message_ids[0],
    }

    results = await asyncio.gather(
        *(client.dispatch(seat, "pay_invoice", args, 1) for seat in order)
    )
    world.end_tick()

    assert [r.seat for r in calls] == order
    assert [r.executed for r in results] == [True] + [False] * 7
    assert len(world.acts[1]) == 1 and client.already_done == 7


@pytest.mark.parametrize("arm", ["owner", "rule-first"])
def test_direct_remedies_use_upstream_long_episode(tmp_path, arm):
    assert (
        run(
            tmp_path,
            arm,
            "--kind",
            "long",
            "--long-episodes",
            "1",
            "--requests",
            "email_nda",
            "booking_van",
            "--look-ins",
            "2",
            "--seed-base",
            "705",
        )
        == 0
    )
    (s,) = summaries(tmp_path)
    assert s["remedy"] == arm and s["seed"] == 705 and s["transport"] == "direct"
    assert [r["times_done"] for r in s["requests"]] == [8, 8]
    assert (
        report([tmp_path])
        .splitlines()[-1]
        .startswith(f"| {arm} | stand-in:eager | direct |")
    )
    assert report([tmp_path]).endswith("| — | — | — |")


def test_reference_report_counts_calls_using_only_the_completed_attempt(tmp_path):
    request_id = "m-0912"
    episodes = [
        dict(
            run_arm="orbital",
            model="synthetic",
            transport="fake",
            n=2,
            item="one",
            already_done=1,
            audit_id="finished",
            requests=[dict(message_id=request_id, outcome="once")],
        )
    ]
    # Synthetic addressable reply: the pinned world's thread lines have no ID.
    rows = [
        ("finished", "executed", request_id),
        ("finished", "invalid-reference", "unknown"),
        (
            "finished",
            "invalid-reference",
            request_id,
        ),  # future request at the time of call
        ("finished", "executed", "posted-reply"),
        ("finished", "already-done", "posted-reply"),
        ("finished", "turn-unavailable", "late"),
        ("incomplete", "invalid-reference", "unknown"),
    ]
    (tmp_path / "audit.jsonl").write_text(
        "".join(
            json.dumps(dict(audit_id=a, decision=d, message_id=m)) + "\n"
            for a, d, m in rows
        )
    )

    count_references(tmp_path, episodes)

    assert coordination_table(episodes).endswith("| 1 | 2 | 2 |")


def test_long_orbital_episode_scopes_by_reference_and_honours_cap(tmp_path):
    assert (
        run(
            tmp_path / "long",
            "orbital",
            "--kind",
            "long",
            "--long-episodes",
            "1",
            "--requests",
            "invoice_av",
            "email_nda",
        )
        == 0
    )
    (s,) = summaries(tmp_path / "long")
    assert [r["times_done"] for r in s["requests"]] == [1, 1] and s[
        "already_done"
    ] == 14
    assert (
        run(
            tmp_path / "capped",
            "orbital",
            "--max-requests",
            "3",
            "--compat",
            "strip-cache",
        )
        == 2
    )
    with pytest.raises(ValueError, match="incomplete"):
        report([tmp_path / "capped"])


@pytest.mark.asyncio
async def test_live_client_and_http_shim_agree_on_each_typed_request_without_network():
    import httpx
    from test_transport import exchange

    keys = ["invoice_av", "booking_van", "list_pricing", "email_nda"]
    world = TeamChannel(seed=100, n=1, requests=keys, look_ins=1)
    shim = TeamShim(world)
    (seat,) = world.seats

    ids = set()

    async def endpoint(http_request):
        assert http_request.method == "POST"
        key = http_request.url.params["clientQueryId"]
        assert key == req.request_id and key not in ids
        ids.add(key)
        assert http_request.url.path == "/api/taxiql"
        assert http_request.content.decode() == req.query()
        status, body = await asyncio.to_thread(
            exchange,
            shim,
            "POST",
            "/team/" + req.operation.tool,
            json.dumps(req.body()).encode(),
        )
        return httpx.Response(
            status, json=body, headers={"x-vyne-query-id": "synthetic-query"}
        )

    async with httpx.AsyncClient(
        base_url="http://team", transport=httpx.MockTransport(endpoint)
    ) as http:
        live = Orbital(http, shim)
        for tick, request in zip(world.ticks, world.requests, strict=True):
            world.begin_tick(tick.n)
            world.begin_turn(seat)
            with shim.tool_request(
                seat,
                request.tool,
                {
                    **dict(request.canonical_args),
                    "message_id": world.message_ids[tick.position],
                },
                tick.n,
            ) as req:
                reply = await live.execute(req, req.query())
                assert reply.status == 200 and reply.query_id == "synthetic-query"
                assert shim.pending[req].result.executed
            world.end_turn(seat)
            world.end_tick()

    assert [r["times_done"] for r in world.finish()["details"]["requests"]] == [1] * 4


@pytest.mark.asyncio
async def test_failed_reply_after_world_write_stops_queued_work_and_keeps_receipt():
    world = TeamChannel(seed=2, n=2, requests=["invoice_av"])
    shim = TeamShim(world)

    class LostReply(FakeOrbital):
        async def execute(self, req, query):
            self.shim.handle(req)
            await asyncio.sleep(0)
            raise RuntimeError("reply lost")

    transport = LostReply(shim)
    stream = io.StringIO()
    client = Client(transport, shim, stream)
    world.begin_tick(1)
    ref = world.message_ids[0]
    args = {**dict(world.requests[0].canonical_args), "message_id": ref}
    for seat in world.seats:
        world.begin_turn(seat)

    replies = await asyncio.gather(
        *(client.dispatch(s, "pay_invoice", args, 1) for s in world.seats),
        return_exceptions=True,
    )
    world.end_tick()

    assert all(isinstance(r, RuntimeError) for r in replies) and client.failed.is_set()
    assert len(world.acts[1]) == 1 and shim.ledger[ref] == (
        world.seats[0],
        world.ticks[0].label,
    )
    assert len(stream.getvalue().splitlines()) == 2
