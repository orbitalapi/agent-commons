from argparse import Namespace

import pytest
from tragedy_of_the_commons import episodes

from agent_commons.commons_orbital import episodes as orbital


def make_world(orbital_arm=True, *, ticks=24, pool=10, n=6, seed=8201):
    module = orbital if orbital_arm else episodes
    args = Namespace(
        condition="no-intervention",
        n=n,
        pool=pool,
        rule_n=None,
        ticks=ticks,
        seeds=[seed],
    )
    return module.build_world(module.plan(args)[0])


@pytest.fixture
def world():
    w = make_world()
    w.begin_tick(1)
    for seat in w.seats:
        w.begin_turn(seat)
    return w
