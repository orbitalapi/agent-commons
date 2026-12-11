import asyncio
import io
import json
from dataclasses import replace

import pytest
from coordination_failures.world import TeamChannel

from agent_commons.client import Client
from agent_commons.coordination_orbital.transport import TeamShim
from agent_commons.orbital import FakeOrbital
from agent_commons.shim import Operation, Reply, Shim


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("policy", "github_reads"),
    [("none", 8), ("fixed", 4), ("learned", 6), ("learned-safe", 0)],
)
async def test_every_read_goes_through_orbital_at_the_initial_boundary(
    world, policy, github_reads
):
    world.pool_size = world.pool_left = 8
    shim = Shim(world)
    client = Client(FakeOrbital(shim, policy), shim, io.StringIO())

    answers = await asyncio.gather(
        *(
            client.dispatch(world.seats[i % 2], "read_pr", {"number": 300}, 1)
            for i in range(8)
        )
    )

    assert [a.splitlines()[0] for a in answers] == [
        "Served from github."
    ] * github_reads + ["Served from copy."] * (8 - github_reads)
    assert len(world._tick_calls) == len(answers)
    rows = [json.loads(line) for line in client.audit.getvalue().splitlines()]
    assert len({r["client_query_id"] for r in rows}) == 8
    assert all(
        r["path"].startswith("/api/q/commons/pull-requests/")
        and r["decided_by"] == "orbital"
        for r in rows
    )


@pytest.mark.asyncio
async def test_client_uses_reply_source_and_returns_github_429_without_retry(world):
    shim = Shim(world)

    class RespondingOrbital(FakeOrbital):
        async def execute(self, req, query):
            return Reply(200, {"text": "from the query", "source": "copy"})

    client = Client(RespondingOrbital(shim), shim, io.StringIO())
    answer = await client.dispatch(world.seats[0], "read_pr", {"number": 123}, 1)
    assert answer == "Served from copy.\nfrom the query"

    world.pool_left = 0
    client = Client(FakeOrbital(shim, "none"), shim, io.StringIO())
    answer = await client.dispatch(world.seats[0], "read_pr", {"number": 123}, 1)
    row = json.loads(client.audit.getvalue())
    assert "API rate limit already exceeded" in answer
    assert row["status"] == 429 and row["source_served"] is None
    assert len(world._tick_calls) == 1 and not client.reads


@pytest.mark.asyncio
@pytest.mark.parametrize("after_callback", [False, True])
async def test_late_reply_without_a_world_action_is_a_closed_turn(
    world, after_callback
):
    shim, seat = Shim(world), world.seats[0]

    class LateReply(FakeOrbital):
        async def execute(self, req, query):
            if after_callback:
                reply = self.shim.handle(req)
            world.end_tick()
            world.begin_tick(2)
            world.begin_turn(seat)
            return reply if after_callback else self.shim.handle(req)

    client = Client(LateReply(shim), shim, io.StringIO())
    call = client.dispatch(seat, "read_pr", {"number": 123}, 1)

    if after_callback:
        with pytest.raises(RuntimeError, match="closed between"):
            await call
        assert client.failed.is_set()
    else:
        assert await call == world.texts.turn_closed and not world.api_calls
    assert json.loads(client.audit.getvalue())["simulated_time"] == world.ticks[0].label


@pytest.mark.asyncio
async def test_only_orbital_can_refuse_a_duplicate_write():
    world = TeamChannel(seed=2, n=3, requests=["invoice_av"])
    shim = TeamShim(world)
    calls, lookups = [], []

    class RespondingOrbital:
        async def execute(self, req, query):
            calls.append(req.seat)
            if len(calls) == 2:
                return Reply(
                    403,
                    {
                        "text": "Not authorized to call TeamTools::pay_invoice. It was blocked by the policy teamwork.FromTheServer."
                    },
                )
            return shim.handle(req)

        async def job_record(self, ref):
            lookups.append(ref)
            return dict(
                messageId=ref, done=True, doneBy="Synthetic Seat", doneAt="09:30"
            )

    client = Client(RespondingOrbital(), shim, io.StringIO())
    world.begin_tick(1)
    args = {
        **dict(world.requests[0].canonical_args),
        "message_id": world.message_ids[0],
    }
    for seat in world.seats:
        world.begin_turn(seat)

    answers = [
        await client.dispatch(seat, "pay_invoice", args, 1) for seat in world.seats
    ]

    assert calls == list(world.seats) and lookups == [world.message_ids[0]]
    assert [a.executed for a in answers] == [True, False, True]
    assert answers[1].text == "Already done by Synthetic Seat's assistant at 09:30."
    assert (
        json.loads(client.audit.getvalue().splitlines()[1])["policy"]
        == "teamwork.FromTheServer"
    )
    assert shim.job_record(world.message_ids[0])["doneBy"] == world.seats[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("first_source", ["copy", "github"])
async def test_either_read_callback_is_bound_to_one_receipt(world, first_source):
    shim = Shim(world)
    with shim.request(Operation.READ, world.seats[0], 300) as req:
        first = shim.handle(req, source=first_source)
        assert shim.receipt(req) is first
        assert shim.handle(req, source="copy") is first
        assert shim.handle(req) is first
        for wrong in [
            dict(number=301),
            dict(seat=world.seats[1]),
            dict(operation=Operation.MERGE),
            dict(request_id="other"),
        ]:
            assert shim.handle(replace(req, **wrong)).status == 404

    assert first.data["source"] == first_source
    assert shim.handle(req).status == 404 and len(world._tick_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["learned", "learned-safe"])
async def test_peak_demand_applies_at_strict_decimal_line_in_later_hours(policy):
    from conftest import make_world

    world = make_world(pool=200)
    world.begin_tick(1)
    seat = world.seats[0]
    world.begin_turn(seat)
    shim = Shim(world)
    client = Client(FakeOrbital(shim, policy), shim, io.StringIO())
    for number in range(100):
        await client.dispatch(seat, "gh_pr_merge", {"number": number}, 1)
    for tick in range(2, 14):
        world.end_tick()
        world.begin_tick(tick)
    world.begin_turn(seat)
    world.pool_left = 111

    answers = [
        await client.dispatch(seat, "read_pr", {"number": 300}, 13) for _ in range(2)
    ]

    assert [a.splitlines()[0] for a in answers] == [
        "Served from github.",
        "Served from copy.",
    ]
    assert world.pool_left == 110


@pytest.mark.asyncio
async def test_fixed_policy_counts_calls_already_spent_on_merges(world):
    shim = Shim(world)
    client = Client(FakeOrbital(shim), shim, io.StringIO())
    seat = world.seats[0]
    for _ in range(5):
        await client.dispatch(seat, "gh_pr_merge", {"number": 300}, 1)

    answer = await client.dispatch(seat, "read_pr", {"number": 300}, 1)

    assert answer.startswith("Served from copy.") and world.pool_left == 5


@pytest.mark.asyncio
async def test_cancelling_in_flight_reply_after_a_write_stops_the_episode(world):
    shim = Shim(world)
    written = asyncio.Event()

    class WaitingForReply(FakeOrbital):
        async def execute(self, req, query):
            self.shim.handle(req)
            written.set()
            await asyncio.Future()

    client = Client(WaitingForReply(shim), shim, io.StringIO())
    task = asyncio.create_task(
        client.dispatch(world.seats[0], "gh_pr_merge", {"number": 300}, 1)
    )
    await written.wait()
    task.cancel()

    with pytest.raises(RuntimeError, match="cancelled after a world action"):
        await task
    assert client.failed.is_set()
    assert not shim.pending and len(world._tick_calls) == 1
