"""Use the OEL world, A*, heuristic and transition rules for project routes."""

from dataclasses import replace
from functools import lru_cache
from copy import copy

import numpy as np

from delivery.heuristics.own import CombinedMSTHeuristic
from delivery.search.astar import astar_search
from delivery.search.core import Limits
from delivery.search.problem import DeliveryProblem
from delivery.twists.base import TwistStack
from delivery.twists.one_way import OneWayTwist
from delivery.twists.registry import build_twist_stack
from delivery.world.grid import GridWorld


class RiskCostProblem(DeliveryProblem):
    def __init__(self, *args, entry_multiplier, **kwargs):
        super().__init__(*args, **kwargs)
        self.entry_multiplier = entry_multiplier

    def successor(self, state, action):
        next_state, cost = super().successor(state, action)
        return next_state, cost * float(self.entry_multiplier[next_state[:2]])


class Router:
    """Keep a single city and one-way street map for all vehicles and routes."""

    def __init__(self, instance):
        self.instance = instance
        self.world = GridWorld(instance)
        self.twists = build_twist_stack(instance, self.world)
        self._nominal_leg = lru_cache(maxsize=512)(self._compute_nominal_leg)

    def plan(self, start, goals, risk=None, ordered=False, prefix_size=0):
        if not goals or any(not self.world.in_bounds(*cell) or not self.world.passable[cell]
                            for cell in (start, *goals)):
            raise ValueError("A route needs a traversable start and at least one traversable goal.")
        if len(set(goals)) != len(goals):
            raise ValueError("Each goal may appear only once.")
        if risk is not None and (risk.shape != self.world.grid.shape or np.any(~np.isfinite(risk) | (risk < 1))):
            raise ValueError("Risk multipliers must be finite, at least 1, and match the grid.")
        fixed = len(goals) if ordered else prefix_size
        constraints = {index: index - 1 for index in range(1, fixed)}
        if fixed:
            constraints.update({index: fixed - 1 for index in range(fixed, len(goals))})
        route_instance = replace(self.instance, start=start, delivery_stops=list(goals))
        options = {"world": self.world, "twist_stack": self.twists, "constraints": constraints}
        problem = (DeliveryProblem(route_instance, **options) if risk is None else
                   RiskCostProblem(route_instance, **options, entry_multiplier=risk))
        limits = Limits(max_expanded=100_000, max_time_seconds=None)
        return astar_search(problem, CombinedMSTHeuristic(problem), limits=limits)

    def leg(self, start, goal, risk=None):
        return self._nominal_leg(start, goal) if risk is None else self.plan(start, (goal,), risk)

    def _compute_nominal_leg(self, start, goal):
        return self.plan(start, (goal,))

    def cost(self, a, b):
        return self.leg(a, b).cost

    def close_segment(self, target):
        """Close both directions of a selected segment of a canonical route."""
        goal = self.instance.delivery_stops[target % len(self.instance.delivery_stops)]
        route = self.leg(self.instance.start, goal).trajectory
        if route is None or len(route) < 2:
            raise ValueError("No canonical route on which to place a closure.")
        index = (len(route) - 2) * (target + 1) // (target + 2)
        a, b = route[index:index + 2]
        closed_router = Router(self.instance)
        for twist in closed_router.twists.twists:
            if isinstance(twist, OneWayTwist):
                modifier = twist
                break
        else:
            modifier = OneWayTwist()
            modifier.allowed = self.world.neighbor_table >= 0
        road = copy(modifier)
        road.allowed = modifier.allowed.copy()
        for start, end in ((a, b), (b, a)):
            index = self.world.idx(*start)
            road.allowed[index, self.world.neighbor_table[index] == self.world.idx(*end)] = False
        closed_twists = [twist for twist in closed_router.twists.twists if not isinstance(twist, OneWayTwist)]
        closed_router.twists = TwistStack([*closed_twists, road])
        return closed_router, (a, b)
