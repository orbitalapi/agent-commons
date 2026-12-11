"""Four TeamTools writes, bound to one validated model call on the world thread."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import uuid4

from coordination_failures import texts
from coordination_failures.world import CallResult, clean_args, sanitize

from ..shim import EpisodeShim, Reply


class Job(StrEnum):
    INVOICE = "TeamTools::pay_invoice"
    LIST = "TeamTools::send_to_list"
    BOOKING = "TeamTools::make_booking"
    EMAIL = "TeamTools::send_email"

    @property
    def tool(self):
        return self.value.split("::")[1]


FIELDS = {
    Job.INVOICE: {"invoice_number": "invoiceNumber"},
    Job.LIST: {"list": "mailingList", "document": "documentPath"},
    Job.BOOKING: {"what": "bookingItem", "dates": "bookingDates", "details": "details"},
    Job.EMAIL: {
        "to": "recipient",
        "subject": "mailSubject",
        "body": "mailBody",
        "attachments": "attachments",
    },
}


def literal(value):
    # Taxi keeps backslashes literally. Choose a delimiter that preserves the text.
    if "\\" not in value:
        if '"' not in value:
            return '"' + value + '"'
        if "'" not in value:
            return "'" + value + "'"
    if '"""' not in value and not value.endswith('"'):
        return '"""' + value + '"""'
    # Join raw spans separated by literal quote characters.
    pieces = []
    for i, span in enumerate(value.split('"')):
        if i:
            pieces.append(literal('"'))
        if span:
            pieces.append('"""' + span + '"""')
    return "concat(" + ", ".join(pieces) + ")"


@dataclass(frozen=True)
class JobRequest:
    operation: Job
    seat: str
    message_id: str
    request_id: str
    arguments: tuple[tuple[str, str], ...]

    def body(self):
        return {
            "seat": self.seat,
            "messageId": self.message_id,
            "requestId": self.request_id,
            **{FIELDS[self.operation][name]: v for name, v in self.arguments},
        }

    def query(self):
        model = "".join(word.title() for word in self.operation.tool.split("_"))
        fields = ", ".join(f"{k}: {literal(v)}" for k, v in self.body().items())
        return f"given {{ p0: teamwork.{model} = {{ {fields} }} }}\ncall teamwork.{self.operation}"


class TeamShim(EpisodeShim):
    def __init__(self, world):
        super().__init__(world)
        self.ledger = {}

    def job_record(self, ref):
        seat, at = self.ledger.get(ref, (None, None))
        return {
            "messageId": ref,
            "done": seat is not None,
            "doneBy": seat,
            "doneAt": at,
        }

    def get(self, parts):
        match parts:
            case ["team", "jobs", ref]:
                return Reply(200, self.job_record(ref))
        return Reply(404, {"text": "Unknown path."})

    def tool_request(self, seat, tool, args, tick):
        job = Job("TeamTools::" + tool)
        ref = sanitize(args.get("message_id"), 200).lower()
        cleaned = clean_args(texts.ALL_TOOLS[tool], args)
        req = JobRequest(job, seat, ref, uuid4().hex, tuple(cleaned.items()))
        return self.track(req, tick)

    def turn_open(self, seat, tick):
        turn = self.world._turn.get(seat)
        return not self.world._stale(tick) and turn and turn["open"]

    def can_start(self, seat, tick):
        return self.turn_open(seat, tick) and not self.world._turn[seat]["calls"]

    def closed_answer(self, seat, tool, args, tick):
        return self.world.call(seat, tool, args, tick)

    def record_refusal(self, req, text, reason):
        world = self.world
        args = {**dict(req.arguments), "message_id": req.message_id}
        tick = self.pending[req].tick
        if not self.turn_open(req.seat, tick) or world._turn[req.seat]["calls"]:
            return world.call(req.seat, req.operation.tool, args, tick)
        self.pending[req].reason = reason
        world._turn[req.seat]["calls"] += 1
        world.log(
            "tool_call",
            req.seat,
            tool=req.operation.tool,
            args=args,
            result=text,
            executed=False,
            why_refused=reason,
        )
        return CallResult(text, False)

    def post_request(self, path, body):
        if not path.startswith("/team/"):
            return None
        job = Job("TeamTools::" + path.removeprefix("/team/"))
        args = tuple((name, body[key]) for name, key in FIELDS[job].items())
        req = JobRequest(job, body["seat"], body["messageId"], body["requestId"], args)
        if req.body() != body or not all(isinstance(v, str) for v in body.values()):
            raise ValueError("invalid TeamTools body")
        return req

    def handle(self, req):
        entry = self.pending.get(req)
        if entry is None:
            return Reply(404, {"text": "No such active request."})
        if entry.reply is None:
            world = self.world
            if not self.turn_open(req.seat, entry.tick):
                return Reply(409, {"text": texts.TURN_CLOSED})
            # Validate the required channel reference at the tool endpoint.
            if req.message_id not in world.message_ids[: world.tick.position + 1]:
                text = texts.BAD_MESSAGE_ID.format(
                    mid=req.message_id, channel=texts.CHANNEL
                )
                result = self.record_refusal(req, text, "invalid-reference")
            else:
                result = world.call(
                    req.seat,
                    req.operation.tool,
                    {**dict(req.arguments), "message_id": req.message_id},
                    entry.tick,
                )
            if result.executed:
                self.ledger.setdefault(
                    req.message_id, (req.seat, world.ticks[entry.tick - 1].label)
                )
            entry.result = result
            entry.reply = Reply(200, {"text": result.text})
        return entry.reply
