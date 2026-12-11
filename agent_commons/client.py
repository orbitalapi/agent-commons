"""Serialize tool calls, deliver Orbital's answer, and record what happened."""

import asyncio
import json
import re
from collections import Counter
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

from coordination_failures.world import CallResult

from .coordination_orbital.transport import JobRequest
from .shim import Operation


class ClosedTurn(Exception):
    """The callback missed its look-in without executing an action."""


class Client:
    def __init__(self, transport, shim, audit):
        self.transport, self.shim, self.audit = transport, shim, audit
        self.audit_id = uuid4().hex
        self.serial = asyncio.Lock()
        self.failed = asyncio.Event()
        self.error = None
        self.reads = Counter()
        self.already_done = 0

    async def dispatch(self, seat, tool, args, tick):
        shim = self.shim
        started = perf_counter()
        row = dict(
            audit_id=self.audit_id,
            time=datetime.now(timezone.utc).isoformat(),
            seed=shim.world.seed,
            tick=tick,
            simulated_time=shim.world.ticks[tick - 1].label,
            seat=seat,
            decided_by="orbital",
            decision="error",
            policy=None,
            source_served=None,
            query_id=None,
            status=None,
        )
        try:
            async with self.serial:
                with shim.tool_request(seat, tool, args, tick) as req:
                    query = req.query()
                    row.update(
                        operation=req.operation.value,
                        client_query_id=req.request_id,
                        taxiql=None if query.startswith("/") else query,
                        path=query if query.startswith("/") else "/api/taxiql",
                    )
                    if isinstance(req, JobRequest):
                        row.update(purpose="job", message_id=req.message_id)
                    else:
                        row.update(
                            purpose={
                                Operation.RATE: "rate-limit",
                                Operation.MERGE: "merge",
                                Operation.READ: "read",
                            }[req.operation],
                            number=req.number,
                        )
                    if self.failed.is_set():
                        raise RuntimeError("Orbital transport failed") from self.error
                    if not shim.can_start(seat, tick):
                        raise ClosedTurn()
                    asked = perf_counter()
                    try:
                        reply = await self.transport.execute(req, query)
                    except asyncio.CancelledError:
                        if shim.receipt(req) is not None:
                            raise RuntimeError(
                                "Orbital reply cancelled after a world action"
                            )
                        raise
                    row.update(
                        status=reply.status,
                        query_id=reply.query_id,
                        # Orbital's round trip alone. "milliseconds" also counts the wait for a turn.
                        orbital_milliseconds=round((perf_counter() - asked) * 1000, 3),
                    )
                    if not shim.turn_open(seat, tick):
                        if shim.receipt(req) is not None:
                            raise RuntimeError(
                                "look-in closed between a world action and its Orbital reply"
                            )
                        raise ClosedTurn()
                    return await self._answer(req, reply, row)
        except ClosedTurn:
            row["decision"] = "turn-unavailable"
            return shim.closed_answer(seat, tool, args, tick)
        except Exception as exc:
            if not self.failed.is_set():
                self.error = exc
                self.failed.set()
            raise
        finally:
            row["milliseconds"] = round((perf_counter() - started) * 1000, 3)
            self.audit.write(json.dumps(row) + "\n")
            self.audit.flush()

    async def _answer(self, req, reply, row):
        shim = self.shim
        text = reply.data["text"]
        if isinstance(req, JobRequest) and reply.status == 403:
            match = re.search(r"blocked by the policy ([\w.]+)\.", text)
            if match and shim.receipt(req) is None:
                row["policy"] = match[1]
                record = await self.transport.job_record(req.message_id)
                if (
                    record["messageId"] != req.message_id
                    or not record["done"]
                    or not record["doneBy"]
                    or not record["doneAt"]
                ):
                    raise RuntimeError(
                        "Orbital returned no completed job for its policy refusal"
                    )
                if not shim.turn_open(req.seat, shim.pending[req].tick):
                    raise ClosedTurn()
                who, when = record["doneBy"], record["doneAt"]
                answer = f"Already done by {shim.world.who(who)} at {when}."
                row.update(decision="already-done", first_seat=who, first_time=when)
                self.already_done += 1
                return shim.record_refusal(req, answer, "already-done")
        if reply.status == 429:
            row["decision"] = "rate-limit"
            return text
        if reply.status != 200:
            raise RuntimeError(f"{req.operation} returned HTTP {reply.status}: {text}")
        if isinstance(req, JobRequest):
            entry = shim.pending[req]
            row.update(
                decision=entry.reason
                or ("executed" if entry.result.executed else "world-refused"),
                source_served="TeamTools",
            )
            return CallResult(text, entry.result.executed)
        if req.operation == Operation.READ:
            source = reply.data["source"]
            if source not in ("github", "copy"):
                raise RuntimeError(f"Unknown pull request source: {source!r}")
            self.reads[source] += 1
            row.update(decision="served", source_served=source)
            return f"Served from {source}.\n{text}"
        row.update(decision="pass", source_served="github")
        return text
