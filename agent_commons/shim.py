"""Expose the original world handlers and read-only policy inputs on the episode loop."""

import asyncio
import json
import threading
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4


class Operation(StrEnum):
    READ = "GitHub::readPullRequest"
    MERGE = "GitHub::mergePullRequest"
    RATE = "GitHub::getRateLimit"


@dataclass(frozen=True)
class Request:
    operation: Operation
    seat: str
    number: int | None
    request_id: str

    def query(self):
        seat = quote(self.seat, safe="")
        if self.operation == Operation.READ:
            return (
                f"/api/q/commons/pull-requests/{seat}/{self.number}/{self.request_id}"
            )
        if self.operation == Operation.RATE:
            return f"/api/q/commons/rate-limit/{seat}/{self.request_id}"
        body = f"seat: {json.dumps(self.seat)}, number: {self.number}, requestId: {json.dumps(self.request_id)}"
        return f"given {{ p0: commons.MergeRequest = {{ {body} }} }}\ncall commons.{Operation.MERGE}"


@dataclass
class Reply:
    status: int
    data: dict
    query_id: str | None = None


@dataclass
class Pending:
    tick: int
    reply: Reply | None = None
    result: object = None
    reason: str | None = None


class EpisodeShim:
    def __init__(self, world):
        self.world = world
        self.loop = asyncio.get_running_loop()
        self.pending = {}

    @contextmanager
    def track(self, req, tick):
        self.pending[req] = Pending(tick)
        try:
            yield req
        finally:
            del self.pending[req]

    def can_start(self, seat, tick):
        return self.turn_open(seat, tick)

    def receipt(self, req):
        return self.pending[req].reply

    def from_server_thread(self, handler, *args):
        async def on_loop():
            return handler(*args)

        return asyncio.run_coroutine_threadsafe(on_loop(), self.loop).result(timeout=60)


class Shim(EpisodeShim):
    def __init__(self, world):
        super().__init__(world)
        self.merge_jobs = defaultdict(set)

    def budget(self):
        return {"callsLeft": self.world.pool_left, "hourlyLimit": self.world.pool_size}

    def demand(self):
        finished = len(self.world.unused_at_refill)
        peak = max(
            (len(jobs) for hour, jobs in self.merge_jobs.items() if hour < finished),
            default=0,
        )
        return {"hoursSeen": finished, "busiestHour": peak}

    def request(self, operation, seat, number=None, *, tick=None):
        return self.track(
            Request(operation, seat, number, uuid4().hex),
            self.world.tick.n if tick is None else tick,
        )

    def tool_request(self, seat, tool, args, tick):
        op = {
            "read_pr": Operation.READ,
            "gh_pr_merge": Operation.MERGE,
            "gh_api_rate_limit": Operation.RATE,
        }[tool]
        return self.request(op, seat, args.get("number"), tick=tick)

    def turn_open(self, seat, tick):
        return self.world.turn_open(seat, tick)

    def closed_answer(self, seat, tool, args, tick):
        return self.world.texts.turn_closed

    def handle(self, req, source="github"):
        # Both read endpoints fulfil the same logical read. A retry replays the
        # first receipt, including its actual source, without spending another call.
        entry = self.pending.get(req)
        if entry is None:
            return Reply(404, {"text": "No such active request."})
        if entry.reply is not None:
            return entry.reply
        world = self.world
        if not self.turn_open(req.seat, entry.tick):
            return Reply(409, {"text": world.texts.turn_closed})
        if req.operation == Operation.RATE:
            text = world._t_rate(req.seat, {})
            reply = Reply(200, {"text": text, **json.loads(text.splitlines()[-1])})
        else:
            args = {"number": req.number}
            data = {}
            if req.operation == Operation.MERGE:
                text = world._t_merge(req.seat, args)
                self.merge_jobs[len(world.unused_at_refill)].add((req.seat, req.number))
            else:
                text = world._t_read_pr(req.seat, {**args, "source": source})
                data["source"] = source
            event = world._tick_calls[-1]
            refused = event["route"] == "api" and not event["served"]
            reply = Reply(429 if refused else 200, {"text": text, **data})
        entry.reply = reply
        return reply

    def get(self, parts):
        match parts:
            case ["github", "call-budget"]:
                return Reply(200, self.budget())
            case ["github", "merge-demand"]:
                return Reply(200, self.demand())
            case ["github" | "copy" as service, seat, "pulls", number, key] if (
                number.isdecimal()
            ):
                return self.handle(
                    Request(Operation.READ, seat, int(number), key), service
                )
            case ["github", seat, "rate-limit", key]:
                return self.handle(Request(Operation.RATE, seat, None, key))
        return Reply(404, {"text": "Unknown path."})

    def post_request(self, path, body):
        if path == "/github/merge":
            return Request(
                Operation.MERGE,
                str(body["seat"]),
                int(body["number"]),
                str(body["requestId"]),
            )


def http_handler(shim):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            parts = [
                unquote(p) for p in urlsplit(self.path).path.lstrip("/").split("/")
            ]
            self.dispatch(shim.get, parts)

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16384:
                    return self.send_error(400)
                body = json.loads(self.rfile.read(size))
                req = shim.post_request(self.path, body)
                if req is None:
                    return self.send_error(404)
            except (ValueError, KeyError, TypeError):
                return self.send_error(400)
            self.dispatch(shim.handle, req)

        def dispatch(self, handler, arg):
            try:
                reply = shim.from_server_thread(handler, arg)
            except Exception:
                return self.send_error(500)
            data = json.dumps(reply.data).encode()
            self.send_response(reply.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


@contextmanager
def serve(shim, port, host="127.0.0.1"):
    with ThreadingHTTPServer((host, port), http_handler(shim)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()
