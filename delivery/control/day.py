"""Daily dispatch, in-flight delivery execution, and disruption recovery."""

from dataclasses import replace

import numpy as np

from delivery.control.schedule import FleetProblem, Parcel, Timetable, make_day
from delivery.game.alphabeta import alphabeta_search
from delivery.game.evaluation import MultiFeatureEvaluator
from delivery.game.rivals import assigned_rival_eval, rival_target
from delivery.game.window import AGENT, RIVAL, WindowGame
from delivery.search.problem import TELEPORT, WAIT
from delivery.sim.env import DeliveryEnv
from delivery.world.grid import GridWorld


def distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def move_rival(router, game, env):
    if env.done or env.rival_pos is None:
        return
    if max(abs(a - b) for a, b in zip(env.agent_pos, env.rival_pos)) <= 3:
        game.window_center = env.agent_pos
        state = game.initial_state(agent_pos=env.agent_pos, rival_pos=env.rival_pos, turn=RIVAL,
                                   delivered_mask=env.delivered_mask, extra_state=env.extra_state)
        decision = alphabeta_search(game, state, env.rival_depth, assigned_rival_eval)
        action = decision.best_action
    else:
        target = rival_target(game, env.agent_pos, env.delivered_mask)
        if not router.world.passable[target]:
            target = min((tuple(pos) for pos in np.argwhere(router.world.passable)), key=lambda pos: distance(pos, target))
        path = router.leg(env.rival_pos, target)
        action = path.plan[0] if path.plan else WAIT
        if action == TELEPORT:
            env.step_rival()
            return
    env.step_rival(action if action is not None else WAIT)


def play_route(router, start, goals, seed, risk=None, weights=None, rival=True, max_steps=130,
               extra_rival_moves=0, ordered=False):
    """Execute reusable A* routes and use Alpha-Beta at local encounters."""
    instance = replace(router.instance, start=start, delivery_stops=list(goals))
    world = GridWorld(instance)
    rng = np.random.default_rng(seed)
    rivals = [tuple(map(int, p)) for p in np.argwhere(world.passable) if 7 <= distance(start, p) <= 11]
    rival_start = rivals[int(rng.integers(len(rivals)))] if rivals and rival else None
    env = DeliveryEnv(world, router.twists, slip_p=instance.slip_probability, rng=rng, enable_rival=rival,
                      rival_start=rival_start, rival_depth=instance.adversary_search_depth)
    game = WindowGame(instance, world, router.twists, window_radius=4)
    route = router.leg(start, goals[0], risk) if len(goals) == 1 else router.plan(start, goals, risk, ordered=ordered)
    evaluator = MultiFeatureEvaluator(weights=weights)
    planned_route = route.trajectory or [start]
    actions = iter(route.plan or ())
    trajectory = [start]
    rival_path = [env.rival_pos]
    handoffs = {cell: 0.0 for cell in goals if cell == start}
    replans = slips = 0
    reason = "STEP_LIMIT"
    for _ in range(max_steps):
        if env.done:
            break
        action = next(actions, None)
        if action is None:
            reason = "NO_ROUTE"
            break
        planned_action = action
        if env.rival_pos is not None and max(abs(a - b) for a, b in zip(env.agent_pos, env.rival_pos)) <= 2:
            game.window_center = env.agent_pos
            state = game.initial_state(agent_pos=env.agent_pos, rival_pos=env.rival_pos, turn=AGENT,
                                       delivered_mask=env.delivered_mask, extra_state=env.extra_state)
            decision = alphabeta_search(game, state, instance.adversary_search_depth, evaluator)
            if decision.best_action is not None:
                action = decision.best_action
        if action == TELEPORT:
            expected = router.twists.tunnel_exit(env.agent_pos, world)
        elif action == WAIT:
            expected = env.agent_pos
        else:
            neighbor = world.neighbor_table[world.idx(*env.agent_pos), action]
            expected = world.rc(neighbor) if neighbor >= 0 else None
        _, _, event = env.step(action)
        for stop_index in event["new_deliveries"]:
            handoffs[env.stops[stop_index]] = event["total_cost"]
        for _ in range(1 + extra_rival_moves):
            move_rival(router, game, env)
        trajectory.append(env.agent_pos)
        rival_path.append(env.rival_pos)
        slips += int(event["slipped"])
        if not env.done and (event["slipped"] or action != planned_action or expected != env.agent_pos):
            remaining = tuple(cell for idx, cell in enumerate(goals) if not env.delivered_mask & (1 << idx))
            route = (router.leg(env.agent_pos, remaining[0], risk) if len(remaining) == 1
                     else router.plan(env.agent_pos, remaining, risk, ordered=ordered))
            actions = iter(route.plan or ())
            replans += 1
    if env.captured:
        reason = "INTERCEPTED"
    elif env.done:
        reason = "DELIVERED"
    return {"status": reason, "cost": env.total_cost, "steps": env.step_count, "replans": replans, "slips": slips,
            "planned_route": planned_route, "route": trajectory, "rival": rival_path,
            "delivered": env.delivered_mask.bit_count(),
            "delivered_cells": [cell for cell in goals if cell in handoffs],
            "handoffs": [{"cell": cell, "elapsed_cost": elapsed} for cell, elapsed in handoffs.items()]}


def naive_assignment(parcels, model):
    """Assign FIFO where a trip can safely serve the address and class."""
    loads = dict.fromkeys(model.trips, 0)
    result = {}
    for parcel in parcels:
        trip = next((trip for trip in model.domains[parcel.id] if loads[trip] + parcel.size <= model.capacity), None)
        if trip is not None:
            loads[trip] += parcel.size
            result[parcel.id] = trip
    return result


def simulate_day(router, settings, risk_model, day=0, configuration="C2", disruption=None):
    if configuration not in {"C0", "C1", "C2"} or disruption not in (None, "all", *settings.disruption_events):
        raise ValueError("Choose configuration C0, C1 or C2 and a configured disruption.")
    timetable = Timetable(router, settings)
    parcels = make_day(timetable, day)
    pending = {parcel.id: parcel for parcel in parcels}
    changes, deliveries = [], []
    bay_limits, unavailable = {}, set()
    evidence = {"weather": int(day % 4 == 1), "rush_hour": int(day % 2 == 0)}
    blocked_edge = None
    extra_rival_moves = 0
    demand = len(parcels)
    route_cost = 0.0
    available_at = dict.fromkeys(range(settings.fleet_size), 0)
    slot_budget = timetable.wave_budget * settings.waves_per_slot

    def schedule(now):
        trips = list(timetable.trips(now, unavailable, bay_limits))
        if configuration == "C0":
            unrestricted = [replace(parcel, earliest=now, latest=settings.time_slots - 1) for parcel in pending.values()]
            model = FleetProblem(timetable, unrestricted, trips)
            return naive_assignment(unrestricted, model), "FIFO", model.trips
        model = FleetProblem(timetable, pending.values(), trips)
        solution = model.backtracking()
        if solution.status != "SOLVED":
            solution = model.min_conflicts(day + now, steps=160, restarts=3)
        return solution.assignment, solution.status, model.trips

    events = {event.slot: event for event in settings.disruptions if disruption in (event.type, "all")}
    assignment, status, trips = schedule(0)
    original_schedule = dict(assignment)
    changes.append({"slot": 0, "event": "initial", "status": status, "scheduled": len(assignment)})
    for slot in range(settings.time_slots):
        if event := events.get(slot):
            if event.type == "road_closure":
                router, blocked_edge = router.close_segment(event.target)
                timetable = Timetable(router, settings, timetable.wave_budget)
            elif event.type == "depot_outage":
                for affected in range(slot, slot + event.target):
                    bay_limits[affected] = 0
            elif event.type == "vehicle_breakdown":
                unavailable.add(event.target)
            elif event.type == "rival_swarm":
                extra_rival_moves = event.target
            elif event.type == "rush_parcel":
                for index in range(event.target):
                    cell = timetable.stops[(day + index) % len(timetable.stops)]
                    pending[demand] = Parcel(demand, cell, slot, min(settings.time_slots - 1, slot + 1))
                    demand += 1
            assignment, status, trips = schedule(slot)
            changes.append({"slot": slot, "event": event.type, "target": event.target, "status": status,
                            "scheduled": len(assignment), "pending": len(pending),
                            "assignments": dict(assignment), "closed_edge": blocked_edge})
        active_jobs = {}
        for pid, trip_id in assignment.items():
            if pid in pending and trip_id[1] == slot:
                active_jobs.setdefault(trip_id, []).append(pid)
        for trip_id, ids in sorted(active_jobs.items(), key=lambda pair: (pair[0][2], pair[0][0])):
            trip = trips[trip_id]
            start_time = max(available_at[trip.vehicle], slot * slot_budget + trip.wave * timetable.wave_budget)
            if start_time >= (slot + 1) * slot_budget:
                continue
            jobs = [pending[pid] for pid in ids]
            goals = tuple(cell for cell in trip.stops if any(parcel.cell == cell for parcel in jobs))
            actual_evidence = {**evidence, "rush_hour": int(evidence["rush_hour"] and slot <= 3)}
            risk_map = risk_model.corridor(router.world, actual_evidence)
            multiplier = risk_model.multiplier(router.world, actual_evidence) if configuration == "C2" else None
            seed = np.random.SeedSequence([router.instance.seed, day, slot, trip.vehicle, trip.wave])
            result = play_route(router, timetable.depot, goals, seed, multiplier, max_steps=70,
                                extra_rival_moves=extra_rival_moves, ordered=True)
            round_cost = result["cost"]
            if result["route"][-1] != timetable.depot and result["status"] != "INTERCEPTED":
                returned = play_route(router, result["route"][-1], [timetable.depot], seed.spawn(1)[0],
                                      multiplier, rival=False, max_steps=70)
                round_cost += returned["cost"]
                if returned["status"] != "DELIVERED":
                    available_at[trip.vehicle] = (slot + 1) * slot_budget
            elif result["status"] == "INTERCEPTED":
                available_at[trip.vehicle] = (slot + 1) * slot_budget
            available_at[trip.vehicle] = max(available_at[trip.vehicle], start_time + round_cost)
            handoffs = {handoff["cell"]: handoff["elapsed_cost"] for handoff in result["handoffs"]}
            for parcel in jobs:
                elapsed = handoffs.get(parcel.cell)
                finish_slot = None if elapsed is None else int((start_time + elapsed) // slot_budget)
                on_time = finish_slot is not None and parcel.earliest <= finish_slot <= parcel.latest
                del pending[parcel.id]
                deliveries.append({"parcel": parcel.id, "kind": parcel.kind, "cell": parcel.cell,
                                   "vehicle": trip.vehicle, "slot": slot, "wave": trip.wave, "finish_slot": finish_slot,
                                   "on_time": on_time, "delivered": finish_slot is not None,
                                   "risk": float(risk_map[parcel.cell])})
            route_cost += round_cost
            changes.append({"slot": slot, "wave": trip.wave, "vehicle": trip.vehicle, "event": "trip",
                            "trip": list(ids), "cost_with_return": round_cost, **result})
    trip_logs = [entry for entry in changes if entry["event"] == "trip"]
    return {
        "day": day, "configuration": configuration, "disruption": disruption,
        "on_time_rate": sum(item["on_time"] for item in deliveries) / demand, "cost": route_cost,
        "interceptions": sum(item["status"] == "INTERCEPTED" for item in trip_logs), "parcels": demand,
        "undispatched": len(pending), "initial_schedule": original_schedule,
        "changes": [entry for entry in changes if entry["event"] != "trip"], "trips": trip_logs, "deliveries": deliveries,
    }
