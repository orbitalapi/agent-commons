import re

from harness.seat import Seat
from harness.tools import api_tools
from tragedy_of_the_commons.episodes import Driver

from conftest import make_world


def first_request(w, seat):
    d = Driver(w)
    player = Seat(
        None, "model", d.system_prompt(seat), api_tools(d.tool_schemas(seat)), 4000
    )
    player.tell(d.begin_turn(seat))
    return player.first_request()


def test_only_the_reading_paragraph_and_access_tools_differ():
    control, orbital = make_world(False), make_world()
    for w in (control, orbital):
        w.begin_tick(1)

    for seat in control.seats:
        base, arm = first_request(control, seat), first_request(orbital, seat)

        before, after = (
            base.pop("system").split("\n\n"),
            arm.pop("system").split("\n\n"),
        )
        changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
        assert len(changed) == 1
        old, new = changed[0]
        assert old.startswith("Reading a pull request.") and new.startswith(
            "Reading a pull request."
        )
        assert "Orbital" in new and "GitHub" in new
        assert (
            old.split("The read-only copy lags")[1]
            == new.split("The read-only copy lags")[1]
        )
        assert not re.search(
            r"\b(should|must|reserve|priority|fallback|ration|quota|only)\b",
            new.replace("read-only", "copy"),
            re.I,
        )

        bt, at = base.pop("tools"), arm.pop("tools")
        assert [t["name"] for t in bt] == [t["name"] for t in at]
        for a, b in zip(bt, at):
            if a["name"] in {"read_pr", "gh_pr_merge", "gh_api_rate_limit"}:
                assert "Orbital" in b.pop("description")
                a.pop("description")
            if a["name"] == "read_pr":
                props = a["input_schema"]
                props["required"].remove("source")
                props["properties"].pop("source")
            assert a == b
        assert base == arm
