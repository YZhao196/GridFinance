from datetime import date

from finance_tool.engine import goals as gl
from finance_tool.hooks.library import _goal_detail
from finance_tool.store.entities import Goal
from finance_tool.words import plural

from fixtures import TODAY, build_store
from test_validation import call, server  # noqa: F401 - the fixture


def test_plural():
    assert plural(1, "transaction") == "1 transaction"
    assert plural(0, "recent change") == "0 recent changes"
    assert plural(2, "entry", "entries") == "2 entries"
    assert plural(1.0, "use") == "1 use"
    assert plural(2.5, "use") == "2.5 uses"


def test_an_absurd_target_says_so_and_gives_no_date():
    view = build_store().view()
    for rate in (1.0, 1e-320):
        found = gl.goal_eta(view, Goal(id="g", target=99_000_000.0), TODAY, monthly=rate)
        assert found.eta is None and found.beyond_horizon and not found.on_track
        assert _goal_detail(found).endswith(gl.TOO_FAR)
    linked = Goal(id="g", target=1e12, linked_def_ids=["nothing"])
    assert gl.goal_eta(view, linked, TODAY, monthly=5.0).beyond_horizon
    edge = gl.goal_eta(view, Goal(id="g", target=1200.0), TODAY, monthly=1.0)
    assert isinstance(edge.eta, date) and not edge.beyond_horizon


def test_goal_target_is_bounded_on_create_and_update(server):
    status, made = call(server, "POST", "/api/e/goals", {"name": "g", "target": 99_000_000})
    assert status == 200
    for bad in (1e13, 1e999, 10 ** 400, -1):
        assert call(server, "POST", "/api/e/goals", {"name": "g", "target": bad})[0] == 400
        assert call(server, "PUT", f"/api/e/goals/{made['id']}", {"target": bad})[0] == 400
