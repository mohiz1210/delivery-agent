"""Reproduce the standalone modelling and route-planning lab."""

from collections import deque
from functools import partial
from pathlib import Path
from statistics import median
from timeit import repeat
import json
import tracemalloc

import numpy as np
import pandas as pd

from delivery.agents.hybrid import HybridAgent
from delivery.agents.reflex import ReflexAgent
from delivery.experiments.scenarios import generate_scenario_suite
from delivery.experiments.stages.stage_ablation import MSTOnlyHeuristic
from delivery.experiments.stats import mean_ci
from delivery.heuristics.baselines import ManhattanNearestStopHeuristic, MaxRelaxedDistanceHeuristic
from delivery.heuristics.own import CombinedMSTHeuristic
from delivery.heuristics.variants import WeightedHeuristic
from delivery.instance import get_oel_instance
from delivery.overrides import apply_overrides
from delivery.search.astar import astar_search
from delivery.search.bfs import breadth_first_search
from delivery.search.compact import make_compact_scenario
from delivery.search.core import Limits, SearchStatus
from delivery.search.dls import depth_limited_search
from delivery.search.greedy import greedy_best_first_search
from delivery.search.ids import iterative_deepening_search
from delivery.search.problem import DeliveryProblem
from delivery.search.ucs import uniform_cost_search
from delivery.sim.env import DeliveryEnv
from delivery.sim.runner import run
from delivery.stamp import STAMP, banner, save_table
from delivery.viz.render import render_grid_world
from delivery.world.reference_loops import build_cost_map_loops


SEARCH_NODE_LIMIT = 100_000
DEPTH_NODE_LIMIT = 10_000
DEPTH_LIMIT = 80
METRICS = ("cost", "expanded", "runtime_ms", "peak_kib")


def measure(plan, instance_id, algorithm):
    result = plan()
    # Keep allocation tracing out of the timing measurement. With node limits
    # and no wall-clock cutoff, the traced run performs the same search.
    tracemalloc.start()
    try:
        plan()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return {
        "instance": instance_id,
        "algorithm": algorithm,
        "status": result.status.value,
        "cost": result.cost if result.status == SearchStatus.SUCCESS else None,
        "moves": result.length,
        "expanded": result.metrics.expanded_nodes,
        "runtime_ms": result.metrics.duration_seconds * 1000,
        "peak_kib": peak / 1024,
        "stored": result.metrics.peak_stored,
    }, result


def summarise(rows):
    summaries = []
    for algorithm, group in pd.DataFrame(rows).groupby("algorithm", sort=False):
        counts = group["status"].value_counts()
        summary = {"algorithm": algorithm, "solved": f"{counts.get('SUCCESS', 0)}/{len(group)}"}
        for metric in METRICS:
            values = group[metric].dropna().tolist()
            digits = 1 if metric == "expanded" else 2
            summary[metric] = "N/A"
            if len(values) > 1:
                mean, lower, upper = mean_ci(values)
                summary[metric] = f"{mean:.{digits}f} [{lower:.{digits}f}, {upper:.{digits}f}]"
            elif values:
                summary[metric] = f"{values[0]:.{digits}f} (n=1)"
        summary["limits"] = ", ".join(f"{status}={n}" for status, n in counts.items() if status != "SUCCESS")
        summaries.append(summary)
    return summaries


def check_consistency(problem, heuristic):
    start = problem.initial_state()
    frontier = deque([start])
    seen = {start}
    edges = violations = 0
    largest = 0.0
    while frontier:
        state = frontier.popleft()
        if problem.is_goal(state):
            continue
        value = heuristic(state, problem)
        for successor, _, cost in problem.successors(state):
            edges += 1
            gap = value - cost - heuristic(successor, problem)
            if gap > 1e-9:
                violations += 1
                largest = max(largest, gap)
            if successor not in seen:
                seen.add(successor)
                frontier.append(successor)
    return {"states": len(seen), "edges": edges, "violations": violations, "max_gap": largest}


def benchmark_world(problem):
    world = problem.world
    loop = partial(build_cost_map_loops, world.grid.tolist(), world.terrain_costs)
    vector = world._build_cost_map_vectorized
    np.testing.assert_array_equal(loop(), vector())
    return {
        label: median(repeat(function, number=300, repeat=7)) * 1000 / 300
        for label, function in (("loop_ms", loop), ("numpy_ms", vector))
    }


def memory_budget():
    rows = []
    for budget in (25, 100):
        limits = Limits(max_expanded=100_000, max_time_seconds=None, max_stored_records=budget)
        for seed in range(101, 106):
            problem = DeliveryProblem(make_compact_scenario(seed=seed, n=8, num_stops=1))
            for label, function in (
                ("A*", partial(astar_search, problem, CombinedMSTHeuristic(problem), limits=limits)),
                ("IDS", partial(iterative_deepening_search, problem, max_depth=20, limits=limits)),
            ):
                row, _ = measure(function, f"fixture-{seed}", label)
                rows.append({**row, "budget": budget})
    return rows


def compare_search(problem, key):
    limits = Limits(max_expanded=SEARCH_NODE_LIMIT, max_time_seconds=None)
    depth_limits = Limits(max_expanded=DEPTH_NODE_LIMIT, max_time_seconds=None)
    own = CombinedMSTHeuristic(problem)
    algorithms = {
        "BFS": partial(breadth_first_search, problem, limits=limits),
        "UCS": partial(uniform_cost_search, problem, limits=limits),
        "DLS": partial(depth_limited_search, problem, depth_limit=DEPTH_LIMIT, limits=depth_limits),
        "IDS": partial(iterative_deepening_search, problem, max_depth=DEPTH_LIMIT, limits=depth_limits),
        "Greedy": partial(greedy_best_first_search, problem, own, limits=limits),
        "A*": partial(astar_search, problem, own, limits=limits),
    }
    rows = []
    routes = {}
    for label, function in algorithms.items():
        row, result = measure(function, key, label)
        rows.append(row)
        routes[label] = result.trajectory

    alternatives = {
        "A* + Manhattan": ManhattanNearestStopHeuristic(min(problem.instance.terrain_cost.values())),
        "A* + farthest": MaxRelaxedDistanceHeuristic(problem),
        "A* + MST only": MSTOnlyHeuristic(problem),
        **{f"Weighted A* ({w:g})": WeightedHeuristic(own, weight=w) for w in (1.5, 2, 3)},
    }
    variants = [
        measure(partial(astar_search, problem, heuristic, limits=limits), key, label)[0]
        for label, heuristic in alternatives.items()
    ]
    return rows, variants, routes


def run_oel(output: Path, quick=False, overrides=None):
    from delivery.experiments.oel_report import build_report

    print(banner("CS-370 OEL: MODELLING AND ROUTE PLANNING"))
    canonical = apply_overrides(get_oel_instance(), overrides)
    problems = [("canonical", DeliveryProblem(canonical))]
    count = 3 if quick else 20
    suite = generate_scenario_suite(n_scenarios=count, overrides={"twists": canonical.twists})
    problems.extend((sc.key, DeliveryProblem(sc.instance)) for sc in suite if sc.feasible)
    if len(problems) != count + 1:
        raise RuntimeError(f"Expected {count} certified scenarios, got {len(problems) - 1}")

    canonical_problem = problems[0][1]
    world = canonical_problem.world
    stack = canonical_problem.twists
    figures = output / "figures"
    tables = output / "tables"
    search_rows, variant_rows = [], []
    for key, problem in problems:
        rows, variants, routes = compare_search(problem, key)
        search_rows.extend(rows)
        variant_rows.extend(variants)
        if key == "canonical":
            for name, label in (("bfs", "BFS"), ("astar", "A*")):
                if routes[label] is None:
                    raise RuntimeError(f"Canonical {label} route unavailable")
                render_grid_world(canonical, path=routes[label], name=name, title=f"Canonical {label} route",
                                  output_dir=figures, report_copy=False)
        print(f"Measured {key} | {STAMP}", flush=True)

    # The common deterministic graph permits fair algorithm comparisons.
    # Separately execute in the partially observed city with the same rules.
    reflex = run(ReflexAgent(), DeliveryEnv(world, stack), max_steps=100)
    agent = HybridAgent(canonical, world=world, twists=stack)
    environment = DeliveryEnv(world, stack, slip_p=canonical.slip_probability)
    initially_visible = int(np.count_nonzero(environment.get_percept().get("discovered_mask", np.ones_like(world.grid))))
    fog = run(agent, environment, max_steps=350)
    render_grid_world(canonical, path=reflex.trajectory, name="reflex", title="Canonical reflex trajectory",
                      output_dir=figures, report_copy=False)
    render_grid_world(canonical, path=fog.trajectory, name="fog", title="Stochastic courier execution",
                      output_dir=figures, report_copy=False)

    canonical_rows = [row for row in search_rows if row["instance"] == "canonical"]
    random_rows = [row for row in search_rows if row["instance"] != "canonical"]
    astar_rows = [row for row in search_rows if row["algorithm"] == "A*"]
    optimal = {row["instance"]: row for row in astar_rows}
    heuristic_rows = [*astar_rows, *(row for row in variant_rows if not row["algorithm"].startswith("Weighted"))]
    weighted = [row for row in variant_rows if row["algorithm"].startswith("Weighted")]
    examples = [
        row for row in weighted
        if row["cost"] is not None and optimal[row["instance"]]["cost"] is not None
        and row["cost"] > optimal[row["instance"]]["cost"]
        and row["runtime_ms"] < optimal[row["instance"]]["runtime_ms"]
    ]
    example = min(examples, key=lambda row: row["runtime_ms"] / optimal[row["instance"]]["runtime_ms"], default=None)
    budget = memory_budget()
    data = {
        "stamp": STAMP,
        "quick": quick,
        "scenario_count": count,
        "canonical": canonical_rows,
        "summary": summarise(random_rows),
        "heuristics": summarise([row for row in heuristic_rows if row["instance"] != "canonical"]),
        "consistency": check_consistency(canonical_problem, CombinedMSTHeuristic(canonical_problem)),
        "cost_map": benchmark_world(canonical_problem),
        "weighted": {"variant": example, "optimal": optimal[example["instance"]]} if example else None,
        "memory": [
            {"budget": cap, **row}
            for cap in (25, 100)
            for row in summarise([item for item in budget if item["budget"] == cap])
        ],
        "city": {"id": canonical.id, "size": canonical.n, "start": canonical.start, "stops": canonical.delivery_stops,
                 "terrain": canonical.terrain_cost, "twists": canonical.twists, "slip": canonical.slip_probability},
        "reflex": {"success": reflex.success, "steps": reflex.total_steps,
                   "reason": reflex.failure_reason, "tail": reflex.trajectory[-6:]},
        "fog": {"success": fog.success, "steps": fog.total_steps, "cost": fog.total_cost,
                "delivered": fog.delivered_mask.bit_count(), "initially_visible": initially_visible,
                "replans": agent.replan_counts.to_dict()},
    }
    for name, rows in (
        ("search_runs", search_rows), ("canonical", canonical_rows), ("search_summary", data["summary"]),
        ("heuristic_runs", heuristic_rows), ("heuristic_summary", data["heuristics"]),
        ("weighted_runs", weighted), ("memory_budget_runs", budget), ("memory_budget_summary", data["memory"]),
    ):
        save_table(pd.DataFrame(rows), name, output_dir=tables)
    (output / "numbers.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    build_report(data, output)
    print(f"Report saved to {output / 'report.pdf'} | {STAMP}")
    return data
