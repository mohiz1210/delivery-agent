"""One-command experiments for the semester project."""

from dataclasses import asdict, replace
from pathlib import Path
import json

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from delivery.control.day import distance, play_route, simulate_day
from delivery.control.dispatcher import benchmark_requests, dispatch
from delivery.control.risk import DeliveryRisk
from delivery.control.routing import RiskCostProblem, Router
from delivery.control.schedule import FleetProblem, Timetable, make_day
from delivery.control.settings import load_settings
from delivery.experiments.stats import mean_ci, wilson_ci
from delivery.game.alphabeta import alphabeta_search
from delivery.game.evaluation import EvalWeights, MultiFeatureEvaluator
from delivery.game.minimax import minimax_search
from delivery.game.ordering import make_own_ordering
from delivery.game.window import WindowGame
from delivery.instance import get_canonical_instance
from delivery.llm.client import LLMResponse, MockClient
from delivery.overrides import apply_overrides
from delivery.stamp import STAMP, banner, save_figure, save_table
from delivery.viz.render import NORM, TERRAIN_CMAP, render_grid_world


def interval(values):
    return list(mean_ci(values))


def rival_trials(router, quick):
    city = router.instance
    goals = tuple(sorted(city.delivery_stops, key=lambda cell: distance(city.start, cell))[:2])
    match_city = replace(city, delivery_stops=list(goals))
    game = WindowGame(match_city, router.world, router.twists, window_radius=3, window_center=city.start)
    passable = [tuple(map(int, cell)) for cell in np.argwhere(router.world.passable)]
    nearby = [cell for cell in passable if 2 <= distance(city.start, cell) <= 4 and game.in_window(cell)]
    if not nearby:
        raise ValueError("No passable cells for the local rival benchmark.")
    candidates = {
        "balanced": EvalWeights(),
        "safety": EvalWeights(w_remaining_route=-175, w_rival_dist=300, w_mobility=100),
        "delivery": EvalWeights(w_delivered=420, w_remaining_route=-350, w_rival_dist=95, w_mobility=45),
    }
    tuning = []
    for label, weights in candidates.items():
        for seed in (8001, 8002) if quick else (8001, 8002, 8003, 8004):
            result = play_route(router, city.start, goals, seed, weights=weights, max_steps=65)
            tuning.append({"weights": label, "seed": seed, "status": result["status"],
                           "delivered": result["delivered"], "cost": result["cost"]})
    score = {
        label: (
            sum(row["status"] == "DELIVERED" for row in tuning if row["weights"] == label),
            -sum(row["status"] == "INTERCEPTED" for row in tuning if row["weights"] == label),
            sum(row["delivered"] for row in tuning if row["weights"] == label),
            -sum(row["cost"] for row in tuning if row["weights"] == label),
        )
        for label in candidates
    }
    selected = max(score, key=score.get)
    weights = candidates[selected]
    evaluator = MultiFeatureEvaluator(weights=weights)
    order = make_own_ordering()
    pruning = []
    for depth in range(1, city.adversary_search_depth + 1):
        state = game.initial_state(rival_pos=nearby[0])
        minimax = minimax_search(game, state, depth, evaluator, order)
        alpha = alphabeta_search(game, state, depth, evaluator, order)
        assert np.isclose(minimax.value, alpha.value)
        pruning.append({"depth": depth, "minimax_nodes": minimax.stats.nodes_expanded,
                        "alpha_beta_nodes": alpha.stats.nodes_expanded, "minimax_leaves": minimax.stats.evaluations,
                        "alpha_beta_leaves": alpha.stats.evaluations, "value": alpha.value})
    rows = []
    total = 3 if quick else 30
    for seed in range(9000, 9000 + total):
        result = play_route(router, city.start, goals, seed, weights=weights, max_steps=65)
        rows.append({"seed": seed, "outcome": {"DELIVERED": "Win", "INTERCEPTED": "Loss"}.get(result["status"], "Draw"),
                     "replans": result["replans"], "slips": result["slips"], "cost": result["cost"]})
    aggregate = [
        {"outcome": result, "count": (wins := sum(row["outcome"] == result for row in rows)),
         "rate_ci": list(wilson_ci(wins, total))}
        for result in ("Win", "Draw", "Loss")
    ]
    return {
        "tuning": tuning, "selected": selected, "weights": asdict(weights), "pruning": pruning,
        "games": rows, "game_summary": aggregate, "replans": interval([row["replans"] for row in rows]),
        "goals": goals,
    }


def render_risk_network(risk, figures):
    extra1, extra2 = risk.settings.extra_risk_causes
    layout = {"weather": (.10, .83), "rush_hour": (.36, .83), extra1: (.63, .83), extra2: (.90, .83),
              "congestion": (.37, .49), "delay": (.64, .15)}
    fig, ax = plt.subplots(figsize=(8, 3.5))
    for node, parents in risk.parents.items():
        for parent in parents:
            curve = .32 if (parent, node) == ("weather", "delay") else 0
            ax.annotate("", xy=layout[node], xytext=layout[parent],
                        arrowprops={"arrowstyle": "->", "shrinkA": 23, "shrinkB": 24,
                                    "connectionstyle": f"arc3,rad={curve}"})
    for node, (x, y) in layout.items():
        ax.text(x, y, node.replace("_", " "), ha="center", va="center",
                bbox={"boxstyle": "round,pad=0.4", "facecolor": "#eef3fa", "edgecolor": "#345789"})
    ax.set(xlim=(0, 1), ylim=(0, 1), title="Six-node delivery risk network")
    ax.axis("off")
    save_figure(fig, "network", figures, report_copy=False)
    plt.close(fig)


def risk_trials(router, risk, figures):
    queries = (
        ("Rainy rush hour", "delay", {"weather": 1, "rush_hour": 1}),
        ("Roadside congestion evidence", "delay", {"congestion": 1}),
        ("Cause given congestion", "weather", {"congestion": 1}),
        ("Explaining away", "weather", {"congestion": 1, "rush_hour": 1}),
    )
    rows = []
    for index, (label, target, evidence) in enumerate(queries):
        exact = risk.exact(target, evidence)
        for draws in (1_000, 100_000):
            estimate, accepted = risk.reject(target, evidence, draws, seed=550 + index)
            rows.append({"query": label, "target": target, "evidence": str(evidence), "exact": exact,
                         "draws": draws, "accepted": accepted, "estimated": estimate,
                         "absolute_error": abs(estimate - exact) if estimate is not None else None})
    render_risk_network(risk, figures)
    evidence = {"weather": 1, "rush_hour": 1}
    multiplier = risk.multiplier(router.world, evidence)
    candidates = [router.instance.start, *router.instance.delivery_stops]
    example = None
    for start in candidates:
        for goal in candidates:
            if start == goal:
                continue
            nominal = router.leg(start, goal)
            adjusted = router.leg(start, goal, multiplier)
            if nominal.plan and adjusted.plan and nominal.plan != adjusted.plan:
                problem = RiskCostProblem(
                    replace(router.instance, start=start, delivery_stops=[goal]),
                    world=router.world, twist_stack=router.twists, entry_multiplier=multiplier,
                )
                state = problem.initial_state()
                nominal_risk_cost = 0.0
                for action in nominal.plan:
                    state, step_cost = problem.successor(state, action)
                    nominal_risk_cost += step_cost
                if nominal_risk_cost <= adjusted.cost + 1e-8:
                    continue
                example = {"start": start, "goal": goal, "nominal": nominal.cost, "nominal_risk": nominal_risk_cost,
                           "adjusted": adjusted.cost, "nominal_route": nominal.trajectory, "risk_route": adjusted.trajectory}
                break
        if example:
            break
    if example:
        fig, panels = plt.subplots(1, 2, figsize=(9, 4))
        for ax, key, label in zip(panels, ("nominal_route", "risk_route"), ("Nominal", "Risk-aware")):
            ax.imshow(router.world.grid, cmap=TERRAIN_CMAP, norm=NORM, origin="upper")
            rows_coords, cols_coords = zip(*example[key])
            ax.plot(cols_coords, rows_coords, color="#ff7918", linewidth=2)
            ax.scatter([cols_coords[0], cols_coords[-1]], [rows_coords[0], rows_coords[-1]], c=["#00cccc", "#e73540"])
            ax.set_title(label)
        save_figure(fig, "risk_routes", figures, report_copy=False)
        plt.close(fig)
    return {"training_runs": risk.episodes, "cpts": risk.table(), "queries": rows, "route_example": example}


def evaluate_dispatcher(router, risk, client=None, days=None):
    dispatch_rows = []
    traces = []
    cases = [(request, expected, arguments, reject, client, False)
             for request, expected, arguments, reject in benchmark_requests(risk.settings)]
    if client is None:
        for tag, name, args in (("wrong tool", "delete_schedule", {}),
                                ("invented argument", "plan_route", {"stops": [99]})):
            response = LLMResponse("", [{"function": {"name": name, "arguments": json.dumps(args)}}])
            cases.append((f"Injected model response: {tag}", "plan_route", {}, True, MockClient([response]), True))
    for request, expected, arguments, reject, backend, injection in cases:
        result = dispatch(request, router, risk, client=backend, cached_days=days)
        tool = result.get("tool")
        status = result["status"]
        wrong = tool is not None and tool != expected
        actual = result.get("arguments", {})
        if tool in {"simulate", "reschedule"} and status == "VERIFIED":
            actual = {"day": 0, **actual}
        wrong_arguments = status == "VERIFIED" and not reject and not wrong and actual != arguments
        passed = (tool == expected and status == "VERIFIED" and not reject and not wrong_arguments) or (
            reject and not wrong and status in {"REJECTED", "CLARIFY"}
        )
        traces.append({"request": request, **result})
        dispatch_rows.append({"request": request, "expected_tool": expected, "actual_tool": tool,
                              "expected_rejection": reject, "status": status, "wrong_tool": wrong,
                              "wrong_arguments": wrong_arguments,
                              "argument_error": f"Expected {arguments}, received {actual}" if wrong_arguments else
                              (result.get("error", "") if status == "REJECTED" and not wrong else ""),
                              "provider_error": result.get("error", "") if status == "ERROR" else "",
                              "fault_injection": injection, "passed": passed})
        print(f"Dispatcher check {len(dispatch_rows)}/{len(cases)}: {status} | {STAMP}", flush=True)
    return dispatch_rows, traces


def run_project(output, quick=False, settings_path=None, overrides=None, client=None):
    from delivery.control.report import build_project_report

    print(banner("SMART CITY DELIVERY CONTROL TOWER"), flush=True)
    instance = apply_overrides(get_canonical_instance(), overrides)
    settings = load_settings(instance, settings_path)
    router = Router(instance)
    risk = DeliveryRisk(settings, instance.seed, router)
    output.mkdir(parents=True, exist_ok=True)
    figures, tables = output / "figures", output / "tables"
    rival = rival_trials(router, quick)
    print(f"Rival benchmark completed ({len(rival['games'])} games) | {STAMP}", flush=True)
    scheduling = []
    timetable = Timetable(router, settings)
    for stress in (False, True):
        parcels = make_day(timetable, day=0, stress=stress)
        problem = FleetProblem(timetable, parcels, timetable.trips())
        for label, solve in (("MRV + forward checking", problem.backtracking),
                             ("Min-conflicts", lambda: problem.min_conflicts(instance.seed))):
            result = solve()
            assert result.status != "SOLVED" or not problem.conflicts(result.assignment)
            scheduling.append({"instance": "Stress" if stress else "Daily", "parcels": len(parcels),
                               "method": label, "status": result.status, "tried": result.tried, "seconds": result.seconds})
    risk_results = risk_trials(router, risk, figures)
    rows = []
    days = {}
    for day in range(2 if quick else 10):
        event = None if day % 4 == 0 else settings.disruption_events[day % 4 - 1]
        for config in ("C0", "C1", "C2"):
            result = simulate_day(router, settings, risk, day=day, configuration=config, disruption=event)
            if config == "C2":
                days[day, event] = result
            rows.append({key: result[key] for key in
                         ("day", "configuration", "disruption", "on_time_rate", "cost", "interceptions", "undispatched")})
        print(f"Paired day {day + 1} completed | {STAMP}", flush=True)
    summary = [
        {"configuration": config, **{
            metric: interval([row[metric] for row in rows if row["configuration"] == config])
            for metric in ("on_time_rate", "cost", "interceptions")
        }}
        for config in ("C0", "C1", "C2")
    ]
    for event in settings.disruption_events:
        if (0, event) not in days:
            days[0, event] = simulate_day(router, settings, risk, 0, disruption=event)
    dispatch_rows, traces = evaluate_dispatcher(router, risk, days=days)
    live_rows, live_traces = evaluate_dispatcher(router, risk, client, days) if client else ([], [])
    for name, records in (
        ("pruning", rival["pruning"]), ("tuning", rival["tuning"]), ("games", rival["games"]),
        ("rival_summary", rival["game_summary"]), ("scheduling", scheduling), ("cpts", risk_results["cpts"]),
        ("risk_queries", risk_results["queries"]), ("days", rows), ("comparison", summary),
        ("dispatcher", dispatch_rows),
    ):
        save_table(pd.DataFrame(records), name, output_dir=tables)
    (output / "dispatcher_traces.json").write_text(json.dumps({"stamp": STAMP, "requests": traces}, indent=2), encoding="utf-8")
    if live_rows:
        save_table(pd.DataFrame(live_rows), "dispatcher_live", output_dir=tables)
        (output / "dispatcher_live_traces.json").write_text(
            json.dumps({"stamp": STAMP, "requests": live_traces}, indent=2), encoding="utf-8",
        )
    demo_events = {event: days[0, event]["changes"] for event in settings.disruption_events}
    demo = days[0, None]
    paths = [trip for trip in demo["trips"] if len(trip["route"]) > 1]
    if paths:
        leg = max(paths, key=lambda parcel: len(parcel["route"]))
        rival_pos = next((cell for cell in reversed(leg["rival"]) if cell is not None), None)
        render_grid_world(instance, path=leg["route"], rival_pos=rival_pos, name="day_route",
                          title="Executed delivery and rival position", output_dir=figures, report_copy=False)
    (output / "normal_day.json").write_text(json.dumps({"stamp": STAMP, **demo}, indent=2), encoding="utf-8")
    data = {"stamp": STAMP, "settings": asdict(settings), "instance": instance.to_dict(), "rival": rival, "scheduling": scheduling,
            "risk": risk_results, "summary": summary, "days": rows, "dispatcher": dispatch_rows,
            "provider": "offline rules plus scripted fault injections", "quick": quick,
            "live_dispatcher": live_rows, "live_provider": client.provider if client else None,
            "demo_events": demo_events, "wave_budget": timetable.wave_budget}
    (output / "numbers.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    build_project_report(data, output)
    print(f"Semester report saved at {output / 'report.pdf'} | {STAMP}", flush=True)
    return data
