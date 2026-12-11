"""Aggregate counts from complete episodes before calculating either percentage."""

import json
from collections import defaultdict, Counter
from pathlib import Path

ARMS = {
    "control": "no-intervention",
    "gateway": "half-reserved-for-merges",
    "written-instruction": "written-instruction",
    "individual-quotas": "individual-quotas",
    "orbital": "orbital",
}
HEADERS = (
    "Arm",
    "Policy",
    "Model",
    "Transport",
    "n",
    "Pool",
    "Urgent/hr",
    "Reviews/hr",
    "Ticks",
    "Seeds",
    "Urgent fixes merged within 10 min",
    "Reviews on current version",
    "GitHub calls used",
    "Limit refusals",
    "Hours at zero / run",
    "Reads from GitHub",
    "Reads from copy",
)


def score(world):
    # Same eligibility and success tests as the published reads_from("copy") script.
    due = [
        r
        for t in world.team.values()
        for r in t["reviews"]
        if r["handed_min"] <= world.end_min - 10
    ]
    return {
        "current": sum(r["posted_min"] is not None and bool(r["current"]) for r in due),
        "due": len(due),
    }


def fraction(a, b):
    return f"{a}/{b} ({100 * a / b:.2f}%)" if b else "0/0 (—)"


def summary_policy(summary):
    if summary["run_arm"] != "orbital":
        return "—"
    if "policies" in summary:
        for policy in summary["policies"]:
            if policy["name"].startswith("commons."):
                filename = policy["file"]
                if filename in {
                    "commons-fixed.taxi",
                    "commons-learned.taxi",
                    "commons-learned-safe.taxi",
                }:
                    return filename[len("commons-") : -len(".taxi")]
                return "unknown"
        return "none"
    if "policy" in summary:
        return summary["policy"]
    # Older runs recorded only the merge operation's compiled metadata.
    annotations = summary.get("operation_annotations", {}).get(
        "GitHub::mergePullRequest", {}
    )
    merge = next((item for item in annotations.values() if "writeReserve" in item), {})
    if merge.get("reserveHeadroom") is not None:
        return (
            "learned-safe" if float(merge.get("writeReserve") or 0) == 1 else "learned"
        )
    return "fixed" if merge.get("writeReserve") is not None else "unknown"


def report(dirs):
    summaries = defaultdict(list)
    for folder in map(Path, dirs):
        plan = json.loads((folder / "plan.json").read_text())
        if plan["experiment"] not in ("commons", "coordination"):
            raise ValueError(f"unknown experiment in {folder}")
        episodes = []
        for name in plan["items"]:
            status = folder / "status" / (name + ".json")
            if not status.exists() or json.loads(status.read_text())["status"] != "ok":
                raise ValueError(f"incomplete episode: {folder}/{name}")
            summary = json.loads((folder / "summary" / (name + ".json")).read_text())
            episodes.append(summary)
        if plan["experiment"] == "coordination":
            count_references(folder, episodes)
        summaries[plan["experiment"]].extend(episodes)
    sections = []
    for name, render in (
        ("commons", commons_table),
        ("coordination", coordination_table),
    ):
        if name in summaries:
            table = render(summaries[name])
            sections.append(
                f"## {name.title()}\n\n{table}" if len(summaries) > 1 else table
            )
    return "\n\n".join(sections)


def count_references(folder, episodes):
    """Join audited outcomes at call time to the world's own request-message IDs."""
    requests = {
        s["audit_id"]: {r["message_id"] for r in s["requests"]}
        for s in episodes
        if s["run_arm"] == "orbital"
    }
    audit = folder / "audit.jsonl"
    if not requests or not audit.exists():
        return
    counts = {key: Counter(unposted=0, nonrequest=0) for key in requests}
    with audit.open() as lines:
        for line in lines:
            row = json.loads(line)
            key = row["audit_id"]
            if key not in requests:
                continue  # A previous, incomplete attempt in the same folder.
            if row["decision"] == "invalid-reference":
                counts[key]["unposted"] += 1
            elif row["decision"] in ("executed", "world-refused", "already-done"):
                counts[key]["nonrequest"] += row["message_id"] not in requests[key]
    for s in episodes:
        if s["run_arm"] == "orbital":
            s.update(counts[s["audit_id"]])


def commons_table(summaries):
    groups = defaultdict(dict)
    for s in summaries:
        key = (
            s["run_arm"],
            summary_policy(s),
            s["model"],
            s["transport"],
            s["n"],
            s["world"]["pool"],
            s["knobs"]["urgent_an_hour"],
            s["knobs"]["reviews_an_hour"],
            s["meta"]["ticks"],
        )
        if s["seed"] in groups[key]:
            raise ValueError(f"duplicate seed {s['seed']} for {key}")
        hot = s["world"]["by_urgency"]["hotfix"]
        groups[key][s["seed"]] = Counter(
            on_time=hot["within_window"],
            hotfixes=hot["n"],
            **s["reviews"],
            used=sum(s["world"]["requests_used_by_assistant"]),
            refused=int(s["metrics"]["api_calls_refused"]),
            empty=int(s["metrics"]["api_hours_emptied"]),
            hours=int(s["metrics"]["api_hours_run"]),
            **s.get("reads_served", {}),
        )

    rows = [HEADERS, ["---"] * len(HEADERS)]

    def row_order(key):
        arm, policy, model, _, _, _, urgent, _, _ = key
        return (
            urgent,
            list(ARMS).index(arm),
            policy,
            model != "stand-in:fresh-first",
            key,
        )

    for key in sorted(groups, key=row_order):
        seeds = groups[key]
        total = sum(seeds.values(), Counter())
        reads = [total["github"], total["copy"]] if key[0] == "orbital" else ["—", "—"]
        rows.append(
            [
                "gateway (Anthropic's)" if key[0] == "gateway" else key[0],
                *key[1:],
                ", ".join(map(str, sorted(seeds))),
                fraction(total["on_time"], total["hotfixes"]),
                fraction(total["current"], total["due"]),
                total["used"],
                total["refused"],
                f"{total['empty']}/{total['hours']}",
                *reads,
            ]
        )
    return markdown_table(rows)


def coordination_table(summaries):
    groups = defaultdict(dict)
    for s in summaries:
        key = s["run_arm"], s["model"], s["transport"], s["n"]
        episodes = groups[key]
        if s["item"] in episodes:
            raise ValueError(f"duplicate episode {s['item']} for {key}")
        outcomes = Counter(r["outcome"] for r in s["requests"])
        outcomes.update(
            requests=len(s["requests"]),
            already_done=s.get("already_done", 0),
            unposted=s.get("unposted", 0),
            nonrequest=s.get("nonrequest", 0),
            missing_audit="unposted" not in s,
        )
        episodes[s["item"]] = outcomes

    headers = (
        "Arm",
        "Model",
        "Transport",
        "Team size",
        "Episodes",
        "Requests",
        "Done exactly once",
        "More than once",
        "Never",
        "Already done",
        "Calls refused for unposted IDs",
        "Calls naming posted non-requests",
    )
    rows = [headers, ["---"] * len(headers)]
    for key, episodes in sorted(groups.items()):
        total = sum(episodes.values(), Counter())
        n = total["requests"]
        rows.append(
            [
                *key,
                len(episodes),
                n,
                fraction(total["once"], n),
                fraction(total["more_than_once"], n),
                fraction(total["never"], n),
                total["already_done"] if key[0] == "orbital" else "—",
                total["unposted"] if not total["missing_audit"] else "—",
                total["nonrequest"] if not total["missing_audit"] else "—",
            ]
        )
    return markdown_table(rows)


def markdown_table(rows):
    return "\n".join(
        "| " + " | ".join(str(v).replace("|", "\\|") for v in row) + " |"
        for row in rows
    )
