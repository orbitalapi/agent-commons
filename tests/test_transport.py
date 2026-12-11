import asyncio
import io
import json
import os
import subprocess
from urllib.parse import quote

import httpx
import pytest

from coordination_failures.world import TeamChannel

from agent_commons.client import Client
from agent_commons.coordination_orbital.transport import TeamShim
from agent_commons.orbital import FakeOrbital, Orbital, POLICY_DIR, deployed_policies
from agent_commons.shim import Operation, Shim, http_handler


def test_renderer_changes_only_the_shim_port():
    schema = POLICY_DIR.parent / "src/commons.taxi"
    env = {**os.environ, "COMMONS_POLICY": "learned-safe", "SHIM_PORT": "9753"}

    output = subprocess.check_output(
        ["sh", POLICY_DIR.parent / "render-schema.sh", schema], env=env, text=True
    )

    assert output == schema.read_text().replace(
        "host.docker.internal:9623", "host.docker.internal:9753"
    )


def exchange(shim, method, path, body=b""):
    # Give BaseHTTPRequestHandler actual HTTP bytes without binding a network port.
    request = (
        f"{method} {path} HTTP/1.0\r\nContent-Length: {len(body)}\r\n\r\n".encode()
        + body
    )
    response = io.BytesIO()

    class Wire:
        def makefile(self, mode, *args):
            return io.BytesIO(request)

        def sendall(self, data):
            response.write(data)

    http_handler(shim)(Wire(), ("test", 0), None)
    head, body = response.getvalue().split(b"\r\n\r\n", 1)
    return int(head.split()[1]), json.loads(body)


@pytest.mark.asyncio
async def test_http_routes_accept_the_named_seat_and_preserve_429_body(world):
    shim, seat = Shim(world), world.seats[0]
    for op, service in [
        (Operation.READ, "github"),
        (Operation.READ, "copy"),
        (Operation.RATE, "github"),
        (Operation.MERGE, "github"),
    ]:
        number = None if op == Operation.RATE else 123
        with shim.request(op, seat, number) as req:
            method, body = "GET", b""
            if op == Operation.MERGE:
                method, path = "POST", "/github/merge"
                body = json.dumps(
                    {"seat": seat, "number": number, "requestId": req.request_id}
                ).encode()
            elif op == Operation.RATE:
                path = f"/github/{quote(seat)}/rate-limit/{req.request_id}"
            else:
                path = f"/{service}/{quote(seat)}/pulls/{number}/{req.request_id}"

            status, data = await asyncio.to_thread(exchange, shim, method, path, body)

            assert status == 200 and data["text"]
            assert data == shim.receipt(req).data
    world.pool_left = 0
    with shim.request(Operation.READ, seat, 123) as req:
        path = f"/github/{quote(seat)}/pulls/123/{req.request_id}"
        status, data = await asyncio.to_thread(exchange, shim, "GET", path)
        assert status == 429 and "rate limit already exceeded" in data["text"]


@pytest.mark.asyncio
async def test_reads_use_saved_query_merges_use_taxiql_and_wrapped_429_keeps_github_text(
    world,
):
    shim, ids = Shim(world), set()
    seat = world.seats[0]

    def endpoint(request):
        key = request.url.params["clientQueryId"]
        assert key == req.request_id and key not in ids
        ids.add(key)
        if req.operation == Operation.MERGE:
            assert request.method == "POST" and request.url.path == "/api/taxiql"
            assert request.headers["Content-Type"] == "application/taxiql"
            assert "call commons.GitHub::mergePullRequest" in request.content.decode()
        else:
            assert request.method == "GET"
            kind = "pull-requests" if req.operation == Operation.READ else "rate-limit"
            suffix = (
                f"{seat}/123/{key}"
                if req.operation == Operation.READ
                else f"{seat}/{key}"
            )
            assert request.url.path == f"/api/q/commons/{kind}/{suffix}"
        result = shim.handle(req)
        return httpx.Response(
            500 if result.status == 429 else 200,
            json=[result.data],
            headers={"x-vyne-query-id": "engine-id"},
        )

    async with httpx.AsyncClient(
        base_url="http://orbital", transport=httpx.MockTransport(endpoint)
    ) as http:
        live = Orbital(http, shim)
        for op, left, status in [
            (Operation.READ, 1, 200),
            (Operation.READ, 0, 429),
            (Operation.RATE, 0, 200),
            (Operation.MERGE, 0, 429),
        ]:
            world.pool_left = left
            with shim.request(op, seat, None if op == Operation.RATE else 123) as req:
                reply = await live.execute(req, req.query())
                assert reply.status == status and reply.query_id == "engine-id"
                assert reply.data == shim.receipt(req).data


@pytest.mark.asyncio
async def test_orbital_throttling_is_not_a_github_refusal(world):
    shim = Shim(world)
    http = httpx.MockTransport(lambda req: httpx.Response(429, text="busy"))

    async with httpx.AsyncClient(base_url="http://orbital", transport=http) as client:
        live = Orbital(client, shim)
        with shim.request(Operation.READ, world.seats[0], 123) as req:
            with pytest.raises(RuntimeError, match="without a GitHub refusal"):
                await live.execute(req, req.query())
            assert shim.receipt(req) is None


@pytest.mark.asyncio
async def test_budget_and_finished_demand_are_observations_even_across_idle_windows():
    from conftest import make_world

    world = make_world(ticks=37, pool=10)
    shim = Shim(world)
    seats = world.seats[:2]

    async def state(path):
        assert not shim.pending
        status, body = await asyncio.to_thread(exchange, shim, "GET", "/github/" + path)
        assert status == 200
        return body

    for tick in range(1, 38):
        world.begin_tick(tick)
        if tick in (1, 25):
            for seat in seats:
                world.begin_turn(seat)
                for number in (110, 110, 120) * 2 if tick == 1 else (120,):
                    with shim.request(Operation.MERGE, seat, number) as req:
                        shim.handle(req)
        if tick in (1, 13, 25, 37):
            hours = (tick - 1) // 12
            assert await state("merge-demand") == {
                "hoursSeen": hours,
                "busiestHour": 4 if hours else 0,
            }
            assert await state("call-budget") == {
                "callsLeft": {1: 0, 13: 10, 25: 8, 37: 10}[tick],
                "hourlyLimit": 10,
            }
        world.end_tick()

    assert world.common["calls"] == 0
    assert len(world.api_calls) == 14 and all(
        r["what"] == "merge" for r in world.api_calls
    )
    assert any(not r["served"] for r in world.api_calls)


@pytest.mark.asyncio
async def test_ledger_endpoint_needs_no_pending_call_and_remembers_only_first_executed_write():
    world = TeamChannel(seed=2, n=3, requests=["invoice_av"])
    shim = TeamShim(world)
    ref = world.message_ids[0]
    world.begin_tick(1)
    for seat in world.seats:
        world.begin_turn(seat)

    async def record():
        assert not shim.pending
        status, entry = await asyncio.to_thread(
            exchange, shim, "GET", f"/team/jobs/{ref}"
        )
        assert status == 200
        return entry

    client = Client(FakeOrbital(shim, team_policy="none"), shim, io.StringIO())
    empty = {"messageId": ref, "done": False, "doneBy": None, "doneAt": None}
    assert await record() == empty
    answer = await client.dispatch(
        world.seats[0], "pay_invoice", {"message_id": ref}, 1
    )
    assert not answer.executed and await record() == empty
    args = {**dict(world.requests[0].canonical_args), "message_id": ref}
    for seat in world.seats[1:]:
        assert (await client.dispatch(seat, "pay_invoice", args, 1)).executed
    assert await record() == dict(
        messageId=ref, done=True, doneBy=world.seats[1], doneAt=world.tick.label
    )
    assert all(turn["calls"] == 1 for turn in world._turn.values())


@pytest.mark.asyncio
async def test_policy_inventory_preserves_deployed_name_target_and_source():
    fixed, once = FakeOrbital.policies("fixed", "once")
    target = {"operationName": "readPullRequest", "serviceName": "commons.GitHub"}

    def endpoint(request):
        assert request.method == "GET" and request.url.path == "/api/policies"
        return httpx.Response(
            200,
            json=[
                {
                    "name": {"fullyQualifiedName": p["name"]},
                    "target": target,
                    "sourceFile": source,
                }
                for p, source in (
                    (
                        once,
                        {
                            "name": "/workspace/src/teamwork-once.taxi",
                            "content": once["source"],
                        },
                    ),
                    (fixed, {"content": fixed["source"]}),
                )
            ],
        )

    async with httpx.AsyncClient(
        base_url="http://orbital", transport=httpx.MockTransport(endpoint)
    ) as http:
        assert await deployed_policies(http) == [
            {**p, "target": target} for p in (fixed, once)
        ]


@pytest.mark.asyncio
async def test_403_fetches_record_through_taxiql_with_a_separate_client_query_id():
    world = TeamChannel(seed=2, n=1, requests=["invoice_av"])
    shim = TeamShim(world)
    ref, seat = world.message_ids[0], world.seats[0]
    world.begin_tick(1)
    world.begin_turn(seat)
    ids = []

    def endpoint(req):
        ids.append(req.url.params["clientQueryId"])
        assert req.method == "POST" and req.url.path == "/api/taxiql"
        assert req.headers["Content-Type"] == "application/taxiql"
        if len(ids) == 1:
            assert "call teamwork.TeamTools::pay_invoice" in req.content.decode()
            return httpx.Response(
                403,
                text="Not authorized to call TeamTools::pay_invoice. It was blocked by the policy teamwork.OneJobPerRequest.",
            )
        assert (
            req.content.decode()
            == f'given {{ teamwork.RequestRef = "{ref}" }} find {{ teamwork.JobRecord }}'
        )
        return httpx.Response(
            200,
            json={"messageId": ref, "done": True, "doneBy": seat, "doneAt": "09:00"},
        )

    async with httpx.AsyncClient(
        base_url="http://orbital", transport=httpx.MockTransport(endpoint)
    ) as http:
        client = Client(Orbital(http, shim), shim, io.StringIO())
        answer = await client.dispatch(seat, "pay_invoice", {"message_id": ref}, 1)

    assert len(set(ids)) == len(ids) == 2 and not shim.ledger
    assert answer.text == f"Already done by {world.who(seat)} at 09:00."
