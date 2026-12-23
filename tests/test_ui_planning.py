"""Tests for UI Planning Parity and Step-by-Step Execution (§7.7, M10.2)."""

from dataclasses import replace

import pytest

from delivery.search.astar import astar_search
from delivery.search.compact import make_compact_scenario
from delivery.search.problem import DeliveryProblem
from delivery.heuristics.own import CombinedMSTHeuristic
from delivery.twists.registry import build_twist_stack
from delivery.ui import backend
from delivery.ui.backend import UISimSession, build_configured_instance, run_ui_plan
from delivery.world.grid import GridWorld


pytestmark = pytest.mark.usefixtures("reference_ui_city")

def test_ui_plan_matches_cli_backend_parity():
    inst = build_configured_instance(
        slip_probability=0.0,
        start=(4, 20),
        stops=[(5, 15), (6, 10)],
        twists=["one_way_streets"],
        rival_depth=4,
        seed=42,
    )
    ui_res = run_ui_plan(inst, algo="astar", heuristic="own")

    world = GridWorld(inst)
    twists = build_twist_stack(inst, world)
    prob = DeliveryProblem(inst, world=world, twist_stack=twists)
    cli_res = astar_search(prob, CombinedMSTHeuristic(prob))

    assert ui_res["success"] is True
    assert ui_res["cost"] == pytest.approx(cli_res.cost)
    assert ui_res["plan"] == cli_res.plan
    assert ui_res["expanded"] == cli_res.metrics.expanded_nodes


def test_ui_plan_reports_honest_dnf_on_tight_dls():
    inst = build_configured_instance(
        slip_probability=0.0,
        start=(4, 20),
        stops=[(5, 15), (16, 1), (15, 12), (9, 7), (6, 10)],
        twists=["one_way_streets"],
        rival_depth=4,
        seed=42,
    )
    res = run_ui_plan(inst, algo="dls", depth_limit=5)
    assert res["success"] is False
    assert res["status"] in ("CUTOFF", "NODELIMIT", "FAILED")


@pytest.mark.parametrize("algorithm", ["dls", "ids"])
def test_interactive_plan_falls_back_to_astar_on_node_limit(algorithm):
    from delivery.instance import get_oel_instance

    instance = get_oel_instance()
    expected = run_ui_plan(instance, "astar", "own")
    plan = run_ui_plan(instance, algorithm, "zero", depth_limit=80, max_expanded=1_000, fallback_on_limit=True)
    assert plan["fallback_from"]["algorithm"] == algorithm.upper()
    assert plan["fallback_from"]["status"] == "NODELIMIT"
    assert plan["fallback_from"]["expanded"] == 1_000
    assert plan["success"] and plan["trajectory"] == expected["trajectory"]


def test_assigned_city_dls_finds_its_own_playable_route():
    from delivery.instance import get_oel_instance

    instance = replace(get_oel_instance(), slip_probability=0)
    plan = run_ui_plan(instance, "dls", depth_limit=80, fallback_on_limit=True)
    assert plan["success"] and "fallback_from" not in plan
    assert 0 < plan["length"] <= 80 and plan["expanded"] < 200_000
    session = UISimSession(instance, plan=plan["plan"], algo="dls", depth_limit=80)
    session.play_all(max_steps=80)
    assert session.env.is_done() and session.trajectory == plan["trajectory"]
    assert session.env.total_cost == plan["cost"]


def test_ui_sim_session_step_play_reset():
    inst = build_configured_instance(
        slip_probability=0.0,
        start=(4, 20),
        stops=[(5, 15)],
        twists=[],
        rival_depth=2,
        seed=42,
    )
    sess = UISimSession(inst, enable_rival=False)
    ev1 = sess.step_once()
    assert ev1["step"] == 1
    assert len(sess.trajectory) == 2

    sess.play_all(max_steps=50)
    assert sess.env.is_done() is True
    assert sess.env.total_cost > 0


@pytest.mark.parametrize("heuristic", ["own", "b1"])
def test_selected_astar_route_is_executed_exactly_without_slip(heuristic):
    inst = build_configured_instance(
        slip_probability=0.0,
        start=(4, 20),
        stops=[(5, 15), (16, 1), (15, 12), (9, 7), (6, 10)],
        twists=["fog_partial_observability", "one_way_streets"],
        rival_depth=4,
        seed=42,
    )
    plan = run_ui_plan(inst, algo="astar", heuristic=heuristic)
    assert plan["success"]
    session = UISimSession(inst, plan=plan["plan"], algo="astar", heuristic=heuristic)

    assert session.step_once()["pos"] == list(plan["trajectory"][1])
    session.play_all(max_steps=plan["length"])

    assert session.trajectory == plan["trajectory"]
    assert session.env.step_count == plan["length"]
    assert session.env.total_cost == plan["cost"]
    assert session.env.is_done()
    assert session.replans == 0


def test_slip_replans_from_actual_position_with_selected_astar(monkeypatch):
    inst = build_configured_instance(
        slip_probability=1.0,
        start=(4, 20),
        stops=[(5, 15), (6, 10)],
        twists=["fog_partial_observability", "one_way_streets"],
        rival_depth=4,
        seed=42,
    )
    plan = run_ui_plan(inst, algo="astar", heuristic="b1")
    assert plan["success"]
    session = UISimSession(inst, plan=plan["plan"], algo="astar", heuristic="b1")
    calls = []

    def record_replan(problem, heuristic, limits):
        calls.append((problem.initial_state(), heuristic.name))
        return astar_search(problem, heuristic, limits)

    monkeypatch.setattr("delivery.ui.backend.astar_search", record_replan)
    first = session.step_once()
    assert first["slipped"]
    assert tuple(first["pos"]) != plan["trajectory"][1]
    assert calls[0][0] == (*session.env.agent_pos, session.env.delivered_mask, session.env.extra_state)
    assert "Manhattan" in calls[0][1]

    session.env.slip_p = 0.0
    session.play_all()
    assert session.env.is_done()
    assert session.replans == 1


@pytest.mark.parametrize(("algo", "solver"), [
    ("ucs", "uniform_cost_search"),
    ("bfs", "breadth_first_search"),
    ("greedy", "greedy_best_first_search"),
    ("dls", "depth_limited_search"),
    ("ids", "iterative_deepening_search"),
])
def test_selected_route_and_replan_use_the_same_algorithm(algo, solver, monkeypatch):
    instance = make_compact_scenario(seed=5, n=6, num_stops=2, obstacle_density=0)
    search = getattr(backend, solver)
    roots = []

    def record_search(problem, *args, **kwargs):
        roots.append(problem.initial_state())
        return search(problem, *args, **kwargs)

    monkeypatch.setattr(backend, solver, record_search)
    plan = run_ui_plan(instance, algo=algo, heuristic="b1", depth_limit=9)
    assert plan["success"]
    assert len(roots) == 1

    nominal = UISimSession(instance, plan=plan["plan"], algo=algo, heuristic="b1", depth_limit=9)
    nominal.play_all(max_steps=plan["length"])
    assert nominal.trajectory == plan["trajectory"]
    assert nominal.env.total_cost == plan["cost"]
    assert nominal.env.is_done()
    assert len(roots) == 1

    slippery = UISimSession(
        replace(instance, slip_probability=1.0), plan=plan["plan"], algo=algo, heuristic="b1", depth_limit=9,
    )
    assert slippery.step_once()["slipped"]
    assert len(roots) == 2
    assert roots[-1] == (*slippery.env.agent_pos, slippery.env.delivered_mask, slippery.env.extra_state)
