from dataclasses import replace

from delivery.heuristics.own import CombinedMSTHeuristic
from delivery.instance import get_oel_instance
from delivery.search.astar import astar_search
from delivery.search.problem import NORTH, TELEPORT, DeliveryProblem
from delivery.search.ucs import uniform_cost_search
from delivery.sim.env import DeliveryEnv


def test_assigned_tunnel_agrees_in_search_simulation_and_heuristic():
    city = get_oel_instance()
    original = DeliveryProblem(city)
    start, goal = next(iter(original.twists.portals.items()))
    city = replace(city, start=start, delivery_stops=[goal])
    problem = DeliveryProblem(city)
    result = astar_search(problem, CombinedMSTHeuristic(problem))
    assert result.plan == [TELEPORT]
    assert result.cost == uniform_cost_search(problem).cost
    env = DeliveryEnv(problem.world, problem.twists, slip_p=0)
    env.step(TELEPORT)
    assert env.agent_pos == goal and env.is_done() and env.total_cost == result.cost


def test_assigned_wind_has_nominal_cost_and_can_divert_a_move():
    problem = DeliveryProblem(get_oel_instance())
    world = problem.world
    start = next(
        (row, col) for row in range(1, world.n) for col in range(world.n - 1)
        if world.grid[row, col] == 1 and world.passable[row - 1, col] and world.passable[row, col + 1]
    )
    env = DeliveryEnv(world, problem.twists, slip_p=0)
    env.reset(start_pos=start)
    state = (*start, env.delivered_mask, env.extra_state)
    expected, cost = problem.successor(state, NORTH)
    _, simulated_cost, event = env.step(NORTH)
    assert env.agent_pos == expected[:2] and simulated_cost == cost and not event["wind_drift"]
    env.slip_p = 0.001
    problem.twists.wind.drift_probability = 1
    env.reset(start_pos=start)
    _, _, event = env.step(NORTH)
    assert event["wind_drift"] and env.agent_pos == (start[0], start[1] + 1)
