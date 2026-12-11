"""Run the pinned harness, injecting the seat, transport and SDK at its existing seams."""

import asyncio
import json
import os
import time
from contextlib import AsyncExitStack
from functools import partial
from pathlib import Path

import httpx
from coordination_failures import episodes as team_upstream
from harness import files, look_ins
from harness.cli import _refuse_a_mixed_folder
from harness.client import Client
from harness.seat import Seat
from harness.tools import api_tools
from tragedy_of_the_commons import episodes as upstream

from .commons_orbital import episodes as orbital_arm
from .compat import Compat, RequestLimit
from .coordination_orbital import episodes as team_arm
from .coordination_orbital.transport import TeamShim
from .client import Client as OrbitalClient
from .orbital import FakeOrbital, Orbital, deployed_policies
from .report import ARMS, score, summary_policy
from .shim import Shim, serve
from .standins import scripted_sdk


async def play(glue, ep, world, client, adapter, args):
    drv = glue.driver(world, ep)

    def make(seat):
        cls = getattr(glue, "OrbitalSeat", Seat)
        player = cls(
            client=client,
            model=args.model,
            system=drv.system_prompt(seat),
            tools=api_tools(drv.tool_schemas(seat)),
            max_tokens=glue.DEFAULTS["max_tokens"],
            meta={"episode": ep["name"], "seat": seat},
        )
        if glue is orbital_arm:
            player.world = world
        elif glue is team_arm:
            player.driver = drv
        return player

    episode = asyncio.create_task(
        look_ins.run_episode(
            drv,
            make,
            deadline_s=glue.DEFAULTS["deadline_s"],
            grace_s=glue.DEFAULTS["grace_s"],
            progress=partial(files.write_progress, args.out, ep["name"]),
        )
    )
    tasks = [episode, asyncio.create_task(adapter.stopped.wait())]
    if args.arm == "orbital":
        tasks.append(asyncio.create_task(world.orbital.failed.wait()))
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if adapter.stopped.is_set():
            raise RequestLimit(
                f"stopped at --max-requests {adapter.requests}; incomplete episode excluded"
            )
        if args.arm == "orbital" and world.orbital.failed.is_set():
            raise world.orbital.error
        return await episode
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def attach_client(world, args, stack, http, commons_policy, team_policy):
    shim = TeamShim(world) if args.experiment == "coordination" else Shim(world)
    if http is None:
        transport = FakeOrbital(shim, commons_policy, team_policy)
    else:
        stack.enter_context(
            serve(
                shim,
                int(os.getenv("SHIM_PORT", "9623")),
                os.getenv("SHIM_HOST", "127.0.0.1"),
            )
        )
        transport = Orbital(http, shim)
    audit = stack.enter_context(
        (Path(args.out) / "audit.jsonl").open("a", encoding="utf-8")
    )
    world.orbital = OrbitalClient(transport, shim, audit)


async def run(args):
    coordination = args.experiment == "coordination"
    if coordination:
        glue = team_arm if args.arm == "orbital" else team_upstream
    else:
        glue = orbital_arm if args.arm == "orbital" else upstream
        args.condition = ARMS[args.arm]
        args.rule_n = None
        if getattr(args, "look_in_deadline_s", None):
            # A slow endpoint (two requests at a time) needs longer than the harness's
            # five minutes for fifty agents to take their turn. Recorded in the settings.
            glue.DEFAULTS["deadline_s"] = float(args.look_in_deadline_s)
    args.allow_changed_settings = False
    episodes = orbital_arm.upstream_plan(args) if glue is upstream else glue.plan(args)
    transport = args.orbital if args.arm == "orbital" else "direct"
    settings = {**vars(args), **glue.DEFAULTS, "transport": transport}
    settings.pop("policy", None)
    commons_policy = getattr(args, "policy", None) or os.getenv(
        "COMMONS_POLICY", "fixed"
    )
    team_policy = os.getenv("TEAM_POLICY", "once")
    async with AsyncExitStack() as run_resources:
        http = None
        if transport == "live":
            http = await run_resources.enter_async_context(
                httpx.AsyncClient(
                    base_url=args.orbital_url, timeout=60, trust_env=False
                )
            )
            settings["policies"] = await deployed_policies(http)
        elif transport == "fake":
            settings["policies"] = FakeOrbital.policies(commons_policy, team_policy)
        _refuse_a_mixed_folder(args, settings)
        files.prepare(args.out)
        files.write_plan(
            args.out,
            {
                "experiment": args.experiment,
                "model": args.model,
                "settings": settings,
                "items": [e["name"] for e in episodes],
                "episodes": episodes,
            },
        )
        is_script = args.model.startswith("stand-in:")
        sdk = None
        if not is_script:
            from anthropic import AsyncAnthropic

            # Count every outbound attempt when capped, including harness stream retries.
            sdk = await run_resources.enter_async_context(
                AsyncAnthropic(
                    max_retries=0 if args.max_requests is not None else 8,
                    timeout=glue.DEFAULTS["deadline_s"] + 600,
                )
            )
        adapter = Compat(
            sdk, args.compat.split(",") if args.compat else (), args.max_requests
        )
        client = Client(
            adapter,
            out_dir=args.out,
            max_in_flight=glue.DEFAULTS.get("max_in_flight", 32),
        )
        for ep in episodes:
            name = ep["name"]
            if files.already_done(args.out, name):
                print(f"{args.arm} seed {ep['seed']}: already complete")
                continue
            world = glue.build_world(ep)
            if is_script:
                adapter.sdk = (team_arm.scripted_sdk if coordination else scripted_sdk)(
                    args.model, world
                )
            async with AsyncExitStack() as stack:
                if args.arm == "orbital":
                    attach_client(world, args, stack, http, commons_policy, team_policy)
                try:
                    facts = await play(glue, ep, world, client, adapter, args)
                except RequestLimit as exc:
                    files.write_progress(
                        args.out,
                        name,
                        {"status": "capped", "requests": adapter.requests},
                    )
                    print(str(exc))
                    return 2
                facts.update(
                    model=args.model,
                    settings=settings,
                    finished_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                )
                summary = glue.summary(ep, world, facts["out"], facts)
                summary.update(run_arm=args.arm, transport=transport)
                if args.arm == "orbital":
                    summary.update(
                        audit_id=world.orbital.audit_id,
                        policies=settings["policies"],
                    )
                if coordination:
                    status = "lost" if facts["nobody_acted"] else "ok"
                    if glue is team_arm:
                        summary["already_done"] = world.orbital.already_done
                else:
                    summary["reviews"] = score(world)
                    status = (
                        "handler-error"
                        if world.handler_errors
                        else glue.status(ep, world, facts)
                    )
                    if glue is orbital_arm:
                        summary.update(
                            policy=summary_policy(summary),
                            reads_served=dict(world.orbital.reads),
                        )
                files.write_episode(
                    args.out,
                    name,
                    {
                        "summary_item": name,
                        "model": args.model,
                        "world": json.loads(world.dump()),
                    },
                    summary,
                    status,
                )
                print(f"{args.arm} {name}: {status} ({transport})")
                if status != "ok":
                    return 1
                client.forget(name)
    return 0
