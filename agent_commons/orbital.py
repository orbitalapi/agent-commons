"""Orbital's HTTP API and the offline mirror used for scripted experiments."""

import re
from pathlib import Path
from uuid import uuid4

from .coordination_orbital.transport import JobRequest, literal
from .shim import Operation, Reply

POLICY_DIR = Path(__file__).resolve().parents[1] / "orbital/policies"


async def deployed_policies(http):
    response = await http.get("/api/policies")
    response.raise_for_status()
    policies = []
    for item in response.json():
        source = item["sourceFile"]
        content = source["content"]
        filename = Path(source.get("name") or "").name
        if not (POLICY_DIR / filename).is_file():
            # Only sourceFile.content is guaranteed by the probe.
            filename = next(
                (
                    p.name
                    for p in POLICY_DIR.glob("*.taxi")
                    if p.read_text().strip() == content.strip()
                ),
                filename,
            )
        policies.append(
            dict(
                name=item["name"]["fullyQualifiedName"],
                target=item["target"],
                source=content,
                file=filename,
            )
        )
    return sorted(policies, key=lambda p: p["name"])


class Orbital:
    def __init__(self, client, shim):
        self.client = client
        self.shim = shim

    async def _query(self, query, client_id):
        params = {"clientQueryId": client_id}
        if query.startswith("/"):
            res = await self.client.get(query, params=params)
        else:
            res = await self.client.post(
                "/api/taxiql",
                params=params,
                content=query,
                headers={
                    "Content-Type": "application/taxiql",
                    "Accept": "application/json",
                },
            )
        query_id = res.headers.get("x-vyne-query-id")
        if res.is_error:
            return Reply(res.status_code, {"text": res.text}, query_id)
        body = res.json()
        if isinstance(body, list) and len(body) == 1:
            body = body[0]
        if not isinstance(body, dict):
            raise RuntimeError("Orbital returned an unexpected result shape")
        return Reply(res.status_code, body, query_id)

    async def execute(self, req, query):
        reply = await self._query(query, req.request_id)
        upstream = self.shim.receipt(req)
        if upstream and upstream.status == 429:
            return Reply(429, upstream.data, reply.query_id)
        if reply.status == 429:
            raise RuntimeError(
                "Orbital rate-limited the query without a GitHub refusal"
            )
        if reply.status == 200 and (
            not upstream or not isinstance(reply.data.get("text"), str)
        ):
            raise RuntimeError(
                "Orbital did not return a result from this episode's shim"
            )
        return reply

    async def job_record(self, ref):
        query = f"given {{ teamwork.RequestRef = {literal(ref)} }} find {{ teamwork.JobRecord }}"
        reply = await self._query(query, uuid4().hex)
        if reply.status != 200:
            raise RuntimeError(f"JobRecord lookup failed: {reply.status} {reply.data}")
        return reply.data


class FakeOrbital:
    """Offline mirror of orbital/policies/*.taxi. The live path uses Orbital exclusively."""

    def __init__(self, shim, policy="fixed", team_policy="once"):
        self.shim, self.policy, self.team_policy = shim, policy, team_policy

    @staticmethod
    def policies(policy, team_policy):
        result = []
        for ns, variant in (("commons", policy), ("teamwork", team_policy)):
            if variant == "none":
                continue
            path = POLICY_DIR / f"{ns}-{variant}.taxi"
            content = path.read_text()
            name, target = re.search(
                r"^policy (\w+) against ([\w:]+)", content, re.M
            ).groups()
            result.append(
                dict(
                    name=f"{ns}.{name}",
                    target=f"{ns}.{target}",
                    source=content,
                    file=path.name,
                )
            )
        return result

    def _github_allowed(self):
        budget = self.shim.budget()
        left, limit = budget["callsLeft"], budget["hourlyLimit"]
        if self.policy == "fixed":
            return 2 * left > limit
        demand = self.shim.demand()
        if demand["hoursSeen"] == 0:
            return self.policy == "learned" and 4 * left > limit
        return 10 * left > 11 * demand["busiestHour"]

    async def execute(self, req, query):
        if isinstance(req, JobRequest):
            if (
                self.team_policy == "once"
                and self.shim.job_record(req.message_id)["done"]
            ):
                return Reply(
                    403,
                    {
                        "text": f"Not authorized to call {req.operation}. It was blocked by the policy teamwork.OneJobPerRequest."
                    },
                )
        elif (
            req.operation == Operation.READ
            and self.policy != "none"
            and not self._github_allowed()
        ):
            return self.shim.handle(req, source="copy")
        return self.shim.handle(req)

    async def job_record(self, ref):
        return self.shim.job_record(ref)
