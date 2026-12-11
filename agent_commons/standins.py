"""Adapt Anthropic's own script to the harness SDK and the sourceless read tool."""

from collections import deque

from harness import stand_in
from tragedy_of_the_commons.worlds.apilimit_policies import _known_ready, reads_from


def scripted_sdk(model, world):
    name = model.removeprefix("stand-in:")
    if name in stand_in.GENERIC:
        return stand_in.StandIn(stand_in.GENERIC[name], keep_bodies=False)
    sources = {"fresh-first": "github", "copy-first": "copy"}
    if name not in sources:
        raise ValueError(
            f"unknown stand-in {name!r}; choose from {', '.join(sources | stand_in.GENERIC)}"
        )
    policy = reads_from(sources[name])
    seats = {world.fill(world.system_prompt(s)): s for s in world.seats}
    plans = {}

    def next_call(asked):
        seat = seats[asked.system]
        tick = world.tick.n
        if seat not in plans or plans[seat][0] != tick:
            plans[seat] = tick, deque(policy(world, seat, asked.told))
        queue = plans[seat][1]
        while queue and world._turn[seat]["calls"] < world.limits.tool_calls:
            tool, args = queue.popleft()
            if tool == "__merge_if_ready__":
                change = world._find(seat, args["number"])
                if change is None or not _known_ready(world, seat, change):
                    continue
                tool = "gh_pr_merge"
            elif (
                tool == "read_pr"
                and "source" not in asked.tool(tool)["input_schema"]["properties"]
            ):
                args = {"number": args["number"]}
            elif tool == "post_review":
                # The upstream copy script schedules read + review together. On the
                # Orbital surface the requested read may have received a refusal.
                item = world._review_item(seat, args["number"])
                if not any(r["served"] for r in item["reads"]):
                    continue
            return stand_in.call(tool, **args)
        return stand_in.call("done")

    return stand_in.StandIn(next_call, keep_bodies=False)
