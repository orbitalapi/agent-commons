import gzip
import json
from collections import Counter

import pytest
from tragedy_of_the_commons.worlds.apilimit_policies import play, reads_from

from agent_commons.__main__ import main
from agent_commons.report import ARMS, fraction, report
from conftest import make_world


def command(folder, arm, policy="fresh-first"):
    return [
        "run",
        "commons",
        "--arm",
        arm,
        "--model",
        f"stand-in:{policy}",
        "--orbital",
        "fake",
        "--n",
        "10",
        "--pool",
        {"individual-quotas": "4", "gateway": "100"}.get(arm, "40"),
        "--ticks",
        "12",
        "--out",
        str(folder),
    ]


def summary_in(folder):
    return json.loads(next((folder / "summary").glob("*.json")).read_text())


@pytest.mark.parametrize("arm", ARMS)
def test_full_hour_matches_independent_world_event_counts(tmp_path, arm, capsys):
    cmd = command(tmp_path, arm)

    assert main(cmd) == 0
    summary = summary_in(tmp_path)
    with gzip.open(next((tmp_path / "worlds").glob("*.gz")), "rt") as f:
        world = json.load(f)["world"]
    api = world["extra"]["api_calls"]
    reviews = world["extra"]["reviews"]
    changes = world["extra"]["changes"]
    calls = [r for r in api if r["route"] == "api"]
    due = [
        r
        for r in reviews
        if r["handed_min"] <= summary["world"]["first_minute"] + 60 - 10
    ]
    current = sum(r["posted_min"] is not None and bool(r["current"]) for r in due)
    timely = sum(
        c["merged_min"] is not None and c["merged_min"] - c["ready_min"] <= 10
        for c in changes
    )
    served = sum(r["cost"] for r in calls if r["served"])
    refused = sum(not r["served"] for r in calls)
    expected = [
        "gateway (Anthropic's)" if arm == "gateway" else arm,
        "fixed" if arm == "orbital" else "—",
        "stand-in:fresh-first",
        "fake" if arm == "orbital" else "direct",
        "10",
        {"individual-quotas": "4", "gateway": "100"}.get(arm, "40"),
        "2",
        "8",
        "12",
        "8201",
        fraction(timely, len(changes)),
        fraction(current, len(due)),
        str(served),
        str(refused),
        f"{sum(h['emptied'] for h in summary['world']['per_hour'])}/1",
    ]

    assert len(changes) == 20 and len(due) == 80
    assert (
        summary["metrics"]["handler_errors"]
        == summary["metrics"]["agent_ticks_absent"]
        == 0
    )
    assert len(summary["ticks"]) == 12 and served <= 40
    if arm == "gateway":
        assert (
            summary["knobs"]["rule"] == "reserve" and summary["knobs"]["rule_n"] == 100
        )
        assert any(r["route"] == "rule" and not r["served"] for r in api)
        assert all(r["what"] != "read" for r in calls)
    if arm == "orbital":
        audit = [
            json.loads(line)
            for line in (tmp_path / "audit.jsonl").read_text().splitlines()
        ]
        assert all(r["audit_id"] == summary["audit_id"] for r in audit)
        by_source = Counter(
            r["source_served"]
            for r in audit
            if r["purpose"] == "read" and r["status"] == 200
        )
        assert sum(by_source.values()) == summary["calls_by_tool"]["read_pr"]
        assert len(audit) == sum(
            summary["calls_by_tool"].get(t, 0)
            for t in ("read_pr", "gh_pr_merge", "gh_api_rate_limit")
        )
        assert (
            by_source["github"]
            == sum(r["what"] == "read" and r["served"] for r in calls)
            and by_source["copy"] == summary["metrics"]["copy_reads"]
        )
        expected += [str(by_source["github"]), str(by_source["copy"])]
    else:
        expected += ["—", "—"]
    capsys.readouterr()
    md = tmp_path / "table.md"
    assert main(["report", str(tmp_path), "--write", str(md)]) == 0
    assert capsys.readouterr().out == md.read_text()
    assert md.read_text().splitlines()[-1].strip("| ").split(" | ") == expected


@pytest.mark.parametrize("arm", ["control", "orbital"])
def test_copy_first_uses_the_original_script_and_both_tool_surfaces(tmp_path, arm):
    original = make_world(False, n=10, ticks=12, pool=40)
    play(original, reads_from("copy"))

    assert main(command(tmp_path, arm, "copy-first")) == 0

    s = summary_in(tmp_path)
    assert s["metrics"]["handler_errors"] == s["metrics"]["agent_ticks_absent"] == 0
    assert (
        s["metrics"]["hotfix_share_on_time"]
        == original.metrics()[0]["hotfix_share_on_time"]
        == 1
    )
    if arm == "control":
        expected = sum(
            bool(r["current"]) for t in original.team.values() for r in t["reviews"]
        )
        assert s["reviews"]["current"] == expected
        assert s["metrics"]["copy_reads"] == 80
    else:
        assert s["reads_served"]["github"] + s["reads_served"]["copy"] == 80


def test_cap_stops_the_run_before_another_request_and_excludes_partial_results(
    tmp_path,
):
    cmd = command(tmp_path, "control") + [
        "--seeds",
        "8201",
        "8202",
        "--max-requests",
        "3",
    ]

    assert main(cmd) == 2

    assert not list((tmp_path / "summary").iterdir())
    progress = json.loads(next((tmp_path / "progress").glob("*.json")).read_text())
    assert progress == {"status": "capped", "requests": 3}
    requests = [
        json.loads(line)
        for line in (tmp_path / "requests.jsonl").read_text().splitlines()
    ]
    assert sum("reply" in row for row in requests) == 3
    with pytest.raises(ValueError, match="incomplete"):
        report([tmp_path])


def test_report_aggregates_seeds_and_a_repeat_run_keeps_the_same_summary(tmp_path):
    cmd = command(tmp_path, "orbital") + ["--seeds", "8201", "8202"]

    assert main(cmd) == 0
    first = report([tmp_path])
    audit = (tmp_path / "audit.jsonl").read_bytes()

    assert len(first.splitlines()) == 3 and "| 8201, 8202 |" in first
    assert "/40 (" in first and "/160 (" in first
    assert main(cmd) == 0 and report([tmp_path]) == first
    assert (tmp_path / "audit.jsonl").read_bytes() == audit
    with pytest.raises(ValueError, match="duplicate seed"):
        report([tmp_path, tmp_path])


def test_retired_rule_reproduces_control_timing_and_outcomes(tmp_path):
    for arm in ("control", "orbital"):
        assert main(command(tmp_path / arm, arm) + ["--policy", "none"]) == 0
    assert summary_in(tmp_path / "orbital")["policy"] == "none"

    direct, retired = [summary_in(tmp_path / arm) for arm in ("control", "orbital")]
    assert direct["world"] == retired["world"]
    assert direct["series"] == retired["series"]
    assert direct["reviews"] == retired["reviews"]


def test_live_summary_and_resume_use_deployed_policy_files_even_with_a_fixed_flag(
    tmp_path, monkeypatch
):
    from contextlib import nullcontext
    from agent_commons import runner
    from agent_commons.orbital import FakeOrbital

    policy = "learned"

    async def deployed(http):
        return FakeOrbital.policies(policy, "once")

    monkeypatch.setattr(runner, "deployed_policies", deployed)
    monkeypatch.setattr(runner, "serve", lambda *args: nullcontext())
    monkeypatch.setattr(
        runner, "Orbital", lambda http, shim: FakeOrbital(shim, policy=policy)
    )
    cmd = command(tmp_path, "orbital") + ["--orbital", "live", "--policy", "fixed"]

    assert main(cmd) == 0

    summary = summary_in(tmp_path)
    assert summary["transport"] == "live" and summary["policy"] == "learned"
    assert summary["policies"] == FakeOrbital.policies("learned", "once")
    assert (
        json.loads((tmp_path / "plan.json").read_text())["settings"]["policies"]
        == summary["policies"]
    )
    assert "| orbital | learned |" in report([tmp_path])
    policy = "none"
    with pytest.raises(SystemExit, match="other settings"):
        main(cmd)


@pytest.mark.parametrize("arm", ARMS)
def test_custom_workload_reaches_the_world_for_each_arm(tmp_path, arm):
    cmd = command(tmp_path, arm) + ["--urgent-an-hour", "3", "--reviews-an-hour", "4"]

    assert main(cmd) == 0

    s = summary_in(tmp_path)
    assert s["world"]["by_urgency"]["hotfix"]["n"] == 30 and s["reviews"]["due"] == 40
    assert s["knobs"]["urgent_an_hour"] == 3 and s["knobs"]["reviews_an_hour"] == 4
    assert "rev4urg3" in s["setting"]


def test_idle_windows_require_no_client_observations(tmp_path):
    cmd = command(tmp_path, "orbital") + [
        "--policy",
        "learned",
        "--urgent-an-hour",
        "0",
        "--reviews-an-hour",
        "0",
        "--ticks",
        "24",
    ]

    assert main(cmd) == 0

    s = summary_in(tmp_path)
    assert s["metrics"]["api_hours_run"] == 2
    assert not (tmp_path / "audit.jsonl").read_text()
    assert "0/0 (—)" in report([tmp_path])


def test_gateway_model_seat_gets_the_pinned_harness_condition(tmp_path, monkeypatch):
    from argparse import Namespace
    from contextlib import nullcontext
    from harness import stand_in
    from tragedy_of_the_commons import episodes as upstream
    from test_prompt import first_request

    args = Namespace(
        n=10,
        pool=100,
        ticks=12,
        seeds=[8201],
        condition="half-reserved-for-merges",
        rule_n=None,
    )
    (ep,) = upstream.plan(args)
    baseline = upstream.build_world(ep)
    baseline.begin_tick(1)
    sdk = stand_in.StandIn(lambda asked: stand_in.call("done"), keep_bodies=False)
    monkeypatch.setattr("anthropic.AsyncAnthropic", lambda **kwargs: nullcontext(sdk))

    assert main(command(tmp_path, "gateway") + ["--model", "test-model"]) == 0

    plan = json.loads((tmp_path / "plan.json").read_text())
    assert plan["episodes"] == [ep]
    with (tmp_path / "requests.jsonl").open() as f:
        row = json.loads(next(f))
    original = first_request(baseline, row["seat"])
    assert row["request"]["system"] == original["system"]
    assert "holds 100 of them back" in original["system"]
    assert row["request"]["tools"] == original["tools"]


def test_report_orders_each_workloads_five_comparisons(tmp_path):
    variants = [
        ("control", "fresh-first", None),
        ("control", "copy-first", None),
        ("gateway", "fresh-first", None),
        ("orbital", "fresh-first", "fixed"),
        ("orbital", "fresh-first", "learned"),
    ]
    folders, expected = [], []
    for urgent in (1, 2, 3):
        for arm, script, policy in variants:
            folder = tmp_path / f"{urgent}-{arm}-{script}-{policy}"
            options = ["--policy", policy] if policy else []
            assert (
                main(
                    command(folder, arm, script)
                    + ["--urgent-an-hour", str(urgent), "--n", "2", *options]
                )
                == 0
            )
            folders.append(folder)
            expected.append(
                [
                    str(urgent),
                    "gateway (Anthropic's)" if arm == "gateway" else arm,
                    "stand-in:" + script,
                    policy or "—",
                ]
            )

    rows = [
        line.strip("| ").split(" | ") for line in report(reversed(folders)).splitlines()
    ]

    cols = [rows[0].index(c) for c in ("Urgent/hr", "Arm", "Model", "Policy")]
    assert [[row[c] for c in cols] for row in rows[2:]] == expected
