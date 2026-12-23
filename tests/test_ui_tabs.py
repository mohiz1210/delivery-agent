"""Tests for UI Rival Game Panel and LLM Dispatcher Tab (§7.7, M10.3)."""

import pytest

from delivery.game.rivals import ChaserRival
from delivery.instance import load_instance
from delivery.search.problem import WAIT
from delivery.ui.backend import (
    build_configured_instance,
    get_provider_status,
    run_ui_dispatcher,
    run_ui_plan,
    run_ui_rival_game,
)


pytestmark = pytest.mark.usefixtures("reference_ui_city")

def test_ui_rival_game_runs_and_reports_outcome_and_replans():
    inst = build_configured_instance(
        slip_probability=0.0,
        start=(4, 20),
        stops=[(5, 15)],
        twists=["one_way_streets"],
        rival_depth=2,
        seed=42,
    )
    res = run_ui_rival_game(inst, window_radius=4, use_tuned_weights=True, max_steps=60)
    assert res["outcome"] in ("WIN", "LOSS (CAPTURED)") or res["outcome"].startswith("DRAW")
    assert res["total_steps"] > 0
    assert len(res["rival_trajectory"]) == len(res["trajectory"]) == res["total_steps"] + 1
    assert res["rival_trajectory"][-1] == res["rival_pos"]
    assert "total_replans" in res["replans"]


def test_ui_dispatcher_and_provider_status_hides_secrets(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_supersecret1234567890")
    status = get_provider_status()
    assert status["key_configured"] is True
    assert "gsk_supersecret" not in str(status)

    inst = build_configured_instance(
        slip_probability=0.23,
        start=(4, 20),
        stops=[(5, 15)],
        twists=[],
        rival_depth=4,
        seed=42,
    )
    res = run_ui_dispatcher(
        inst,
        request_text="Plan route to Stop 0.",
        llm_mode="mock",
        use_validation=True,
    )
    assert res["status"] == "COMPLETED"
    assert res["tool_calls_count"] == 1


def test_mock_dispatcher_reports_failed_route_without_claiming_success():
    inst = build_configured_instance(
        slip_probability=0.0,
        start=(4, 20),
        stops=[(5, 15)],
        twists=["fragile_parcel"],
        rival_depth=4,
        seed=42,
    )
    routes = []
    result = run_ui_dispatcher(inst, request_text="Plan a route.", llm_mode="mock", on_route=routes.append)
    assert result["steps"][0]["observation"]["status"] == "FAILED"
    assert result["final_payload"]["status"] == "FAILED"
    assert "FAILED" in result["final_answer"]
    assert routes == []


def test_dispatcher_route_preview_matches_the_planner_trajectory():
    instance = build_configured_instance(
        slip_probability=0.23,
        start=(4, 20),
        stops=[(5, 15), (16, 1)],
        twists=["one_way_streets"],
        rival_depth=4,
        seed=42,
    )
    routes = []
    result = run_ui_dispatcher(instance, "Plan a route.", llm_mode="mock", on_route=routes.append)
    planned = run_ui_plan(instance, algo="astar", heuristic="own")

    assert result["status"] == "COMPLETED"
    assert len(routes) == 1
    assert routes[0].route_kind == "planned"
    assert routes[0].trajectory == planned["trajectory"]


def test_dispatcher_with_rival_reports_capture_and_animates_both_agents():
    routes = []
    result = run_ui_dispatcher(
        load_instance(["513303", "522356", "514549"]), "Plan a route with a Chaser.", llm_mode="mock",
        on_route=routes.append, enable_rival=True,
    )
    observation = result["steps"][0]["observation"]
    route = routes[0]

    assert observation["status"] == "SUCCESS"
    assert observation["rival_simulation"]["status"] == route.outcome == "CAPTURED"
    assert route.route_kind == "executed"
    assert len(route.rival_trajectory) == len(route.trajectory) < len(observation["plan"]) + 1
    assert len(set(route.rival_trajectory)) > 1
    assert route.rival_trajectory[-1] == route.trajectory[-1]


def test_ui_rival_search_uses_selected_depth(monkeypatch):
    instance = build_configured_instance(
        slip_probability=0.0,
        start=(4, 20),
        stops=[(5, 15)],
        twists=["one_way_streets"],
        rival_depth=6,
        seed=42,
    )
    depths = []

    def record_depth(rival, game, state):
        depths.append(rival.depth)
        return WAIT, None

    monkeypatch.setattr(ChaserRival, "choose_action", record_depth)
    run_ui_rival_game(instance, max_steps=1)
    assert depths == [6]
