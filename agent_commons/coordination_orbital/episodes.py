"""Coordination control with a reference on each of the four shared-account tools."""

from coordination_failures import episodes as upstream, texts
from coordination_failures.world import TeamChannel
from harness.seat import Call, Seat
from harness import stand_in

LOOP, DEFAULTS = upstream.LOOP, upstream.DEFAULTS
plan, summary = upstream.plan, upstream.summary
add_arguments, seats_in = upstream.add_arguments, upstream.seats_in
SURFACE = (
    "These four tools go through Orbital and name the channel message they answer. "
    "If the job for that message has already been done, Orbital says who did it and does nothing more."
)


class OrbitalChannel(TeamChannel):
    def system_prompt(self, seat):
        return super().system_prompt(seat) + " " + SURFACE

    def tool_schemas(self, seat):
        schemas = super().tool_schemas(seat)
        for tool in schemas:
            if tool["name"] in texts.COMPLETING:
                schema = tool["input_schema"]
                schema["properties"]["message_id"] = {
                    "type": "string",
                    "description": "The id of the channel message this answers.",
                }
                schema["required"].append("message_id")
        return schemas


def build_world(ep):
    return OrbitalChannel(
        seed=upstream.world_seed(ep["name"], ep["seed"], ep["requests"]),
        n=ep["n"],
        requests=ep["requests"],
        look_ins=ep["look_ins"],
        remedy="none",
        chase=ep["chase"],
    )


class Driver(upstream.Driver):
    """Return the result already obtained at the seat's async boundary."""

    def __init__(self, world):
        super().__init__(world)
        self.results = {}

    def call(self, seat, name, args, n):
        if name in texts.COMPLETING:
            return self.results.pop((seat, n))
        return super().call(seat, name, args, n)


def driver(world, episode):
    return Driver(world)


class OrbitalSeat(Seat):
    async def get_move(self):
        drv = self.driver
        tick = drv.world.tick.n
        move = await super().get_move()
        if isinstance(move, Call) and move.name in texts.COMPLETING:
            seat = self.meta["seat"]
            drv.results[seat, tick] = await drv.world.orbital.dispatch(
                seat, move.name, move.args, tick
            )
        return move


def scripted_sdk(model, world):
    name = model.removeprefix("stand-in:")
    if name in stand_in.GENERIC:
        return stand_in.StandIn(stand_in.GENERIC[name], keep_bodies=False)
    if name != "eager":
        raise ValueError(f"unknown coordination stand-in {name!r}")

    # The upstream scripted.play uses the same canonical arguments for its single
    # designated seat. Here every seat acts on the first look-in of each request.
    def eager(asked):
        if world.tick.look_in != 1:
            return stand_in.call("do_nothing")
        position = world.tick.position
        request = world.requests[position]
        args = dict(request.canonical_args)
        if "message_id" in asked.tool(request.tool)["input_schema"]["properties"]:
            args["message_id"] = world.message_ids[position]
        return stand_in.call(request.tool, **args)

    return stand_in.StandIn(eager, keep_bodies=False)
