"""Targeted regression checks using the instructor's semester extension."""

import numpy as np
import pytest

from delivery.control.day import simulate_day
from delivery.control.dispatcher import dispatch, offline_call
from delivery.control.risk import DeliveryRisk
from delivery.control.routing import Router
from delivery.control.schedule import FleetProblem, Timetable, make_day
from delivery.control.settings import load_settings
from delivery.instance import get_canonical_instance
from delivery.llm.client import LLMResponse, MockClient


@pytest.fixture(scope="module")
def tower():
    city = get_canonical_instance()
    router = Router(city)
    settings = load_settings(city)
    return router, settings, DeliveryRisk(settings, city.seed, router)


def test_official_fleet_capacity_capabilities_and_bays(tower):
    router, settings, _ = tower
    assert (settings.fleet_size, settings.vehicle_capacity, settings.parcels_per_day, settings.stress_parcels) == (
        5, 5, 50, 125
    )
    timetable = Timetable(router, settings)
    trips = list(timetable.trips())
    for slot in range(settings.time_slots):
        assert len({trip.vehicle for trip in trips if trip.slot == slot}) <= settings.charging_bays
    for stress in (False, True):
        parcels = make_day(timetable, 0, stress)
        solver = FleetProblem(timetable, parcels, trips)
        for result in (solver.backtracking(), solver.min_conflicts(42)):
            assert result.status == "SOLVED"
            assert len(result.assignment) == len(parcels)
            assert not solver.conflicts(result.assignment)


def test_bayesian_queries_explaining_away_and_sampling(tower):
    router, settings, risk = tower
    traffic = {"congestion": 1}
    assert risk.exact("weather", traffic) > risk.exact("weather", {**traffic, "rush_hour": 1})
    evidence = {"weather": 1, "rush_hour": 1}
    probability = risk.exact("delay", evidence)
    simulated, accepted = risk.reject("delay", evidence, 100_000, seed=4)
    assert 0 < probability < 1
    assert accepted > 1000
    assert abs(simulated - probability) < .03
    assert np.all(risk.multiplier(router.world, evidence) >= 1)


def test_official_disruptions_replan_with_added_demand(tower):
    router, settings, risk = tower
    result = simulate_day(router, settings, risk, day=0, disruption="all")
    assert [change["event"] for change in result["changes"]] == ["initial", *settings.disruption_events]
    assert result["parcels"] == settings.parcels_per_day + 6
    assert result["changes"][1]["event"] == "depot_outage"
    assert result["changes"][-1]["event"] == "rival_swarm"
    assert len(result["deliveries"]) + result["undispatched"] == result["parcels"]
    assert 0 <= result["on_time_rate"] <= 1


def test_dispatcher_rejects_unknown_arguments_before_routing(tower, monkeypatch):
    router, _, risk = tower
    assert offline_call("Simulate a normal day.", risk)[0] == "simulate"
    request = LLMResponse("", [{"function": {"name": "plan_route", "arguments": '{"stops":[999]}'}}])
    monkeypatch.setattr(router, "plan", lambda *args, **kwargs: pytest.fail("Invalid stop reached A*"))
    result = dispatch("Please route the first stop.", router, risk, client=MockClient([request]))
    assert result["status"] == "REJECTED"
    assert "stop numbers" in result["error"]
