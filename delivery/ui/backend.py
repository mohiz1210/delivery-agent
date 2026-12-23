"""UI Backend Helpers, Configuration Hashing, and Map Rendering (§7.7, M10.1–M10.3).

All UI actions route through the exact same validated backend modules as the CLI
(delivery.overrides, delivery.search, delivery.sim, delivery.game, delivery.llm).
"""

from __future__ import annotations

from collections import deque
import hashlib
import json
from typing import Any, Callable, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from delivery.agents.hybrid import HybridAgent
from delivery.heuristics.base import ZeroHeuristic
from delivery.heuristics.baselines import ManhattanNearestStopHeuristic, MaxRelaxedDistanceHeuristic
from delivery.heuristics.own import CombinedMSTHeuristic
from delivery.instance import Instance, get_canonical_instance
from delivery.llm.tools import DispatcherRoute, DispatcherToolbox
from delivery.overrides import apply_overrides
from delivery.search.astar import astar_search
from delivery.search.bfs import breadth_first_search
from delivery.search.core import Limits, SearchResult, SearchStatus
from delivery.search.dls import depth_limited_search
from delivery.search.greedy import greedy_best_first_search
from delivery.search.ids import iterative_deepening_search
from delivery.search.problem import ACTION_DELTAS, ACTION_NAMES, TELEPORT, DeliveryProblem
from delivery.search.ucs import uniform_cost_search
from delivery.sim.env import DeliveryEnv
from delivery.stamp import STAMP
from delivery.twists.base import TwistStack
from delivery.twists.registry import build_twist_stack
from delivery.viz.render import NORM, TERRAIN_CMAP
from delivery.world.grid import GridWorld


def compute_config_hash(config: Dict[str, Any]) -> str:
    """Computes a canonical SHA-256 hash of UI sidebar configuration for cache keying."""
    raw = json.dumps(config, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def build_configured_instance(
    slip_probability: float,
    start: Tuple[int, int],
    stops: List[Tuple[int, int]],
    twists: List[str],
    rival_depth: int,
    seed: int,
) -> Instance:
    """Builds and validates a configured Instance through delivery.overrides."""
    base = get_canonical_instance()
    overrides = {
        "slip_probability": float(slip_probability),
        "start": tuple(map(int, start)),
        "delivery_stops": [tuple(map(int, s)) for s in stops],
        "twists": list(twists),
        "adversary_search_depth": int(rival_depth),
        "seed": int(seed),
    }
    return apply_overrides(base, overrides)


def run_ui_plan(
    instance: Instance,
    algo: str = "astar",
    heuristic: str = "own",
    depth_limit: int = 100,
    max_expanded: int = 200_000,
    max_time_seconds: float = 15.0,
    fallback_on_limit: bool = False,
) -> Dict[str, Any]:
    """Runs the selected Part B planner on the configured Instance."""
    world = GridWorld(instance)
    twists = build_twist_stack(instance, world)
    problem = DeliveryProblem(instance, world=world, twist_stack=twists)
    limits = Limits(max_expanded=max_expanded, max_time_seconds=max_time_seconds)
    res = _search_ui_problem(problem, algo, heuristic, depth_limit, limits)
    fallback_from = None
    if fallback_on_limit and algo.lower() != "astar" and res.status in {
        SearchStatus.NODELIMIT, SearchStatus.TIMEOUT, SearchStatus.CUTOFF, SearchStatus.MEMORYLIMIT,
    }:
        fallback = _search_ui_problem(problem, "astar", "own", depth_limit, limits)
        if fallback.status == SearchStatus.SUCCESS:
            fallback_from = {
                "algorithm": algo.upper(), "status": res.status.value,
                "expanded": res.metrics.expanded_nodes, "duration_s": res.metrics.duration_seconds,
            }
            res = fallback

    plan = {
        "status": res.status.value,
        "success": res.status == SearchStatus.SUCCESS,
        "cost": float(res.cost) if np.isfinite(res.cost) else None,
        "length": len(res.plan) if res.plan is not None else 0,
        "plan": list(res.plan) if res.plan is not None else [],
        "trajectory": list(res.trajectory) if res.trajectory is not None else [],
        "expanded": res.metrics.expanded_nodes,
        "generated": res.metrics.generated_nodes,
        "peak_stored": res.metrics.peak_stored,
        "duration_s": res.metrics.duration_seconds,
        "failure_reason": res.failure_reason,
    }
    if fallback_from is not None:
        plan["fallback_from"] = fallback_from
    return plan


def _search_ui_problem(
    problem: DeliveryProblem, algo: str, heuristic: str, depth_limit: int, limits: Limits,
) -> SearchResult:
    algo_l = algo.lower()
    h_l = heuristic.lower()
    h_obj = None
    if algo_l in ("astar", "greedy"):
        if h_l == "zero":
            h_obj = ZeroHeuristic()
        elif h_l == "b1":
            h_obj = ManhattanNearestStopHeuristic(min(problem.instance.terrain_cost.values()))
        elif h_l == "b2":
            h_obj = MaxRelaxedDistanceHeuristic(problem)
        else:
            h_obj = CombinedMSTHeuristic(problem)

    if algo_l == "bfs":
        res = breadth_first_search(problem, limits=limits)
    elif algo_l == "ucs":
        res = uniform_cost_search(problem, limits=limits)
    elif algo_l == "dls":
        res = depth_limited_search(problem, depth_limit=depth_limit, limits=limits, prune_revisits=True)
    elif algo_l == "ids":
        res = iterative_deepening_search(problem, max_depth=depth_limit, limits=limits)
    elif algo_l == "greedy":
        res = greedy_best_first_search(problem, heuristic=h_obj, limits=limits)
    elif algo_l == "astar":
        res = astar_search(problem, heuristic=h_obj, limits=limits)
    else:
        raise ValueError(f"Unknown algorithm: {algo}")

    return res


def render_map_figure(
    instance: Instance,
    agent_pos: Optional[Tuple[int, int]] = None,
    rival_pos: Optional[Tuple[int, int]] = None,
    trajectory: Optional[List[Tuple[int, int]]] = None,
    delivered_mask: int = 0,
    title: str = "Delivery City Map",
    *,
    stamp_text: str = STAMP,
    large_avatars: bool = False,
) -> plt.Figure:
    """Renders a stamped Matplotlib grid figure for display in Streamlit."""
    fig, ax = plt.subplots(figsize=(6.5, 6.5))
    ax.imshow(instance.grid, cmap=TERRAIN_CMAP, norm=NORM, origin="upper")

    sr, sc = instance.start
    ax.plot(sc, sr, marker="s", color="#e91e63", markersize=10, label="Depot")

    for idx, (dr, dc) in enumerate(instance.delivery_stops):
        done = bool(delivered_mask & (1 << idx))
        color = "#9e9e9e" if done else "#ffd700"
        ax.plot(dc, dr, marker="*", color=color, markersize=13, markeredgecolor="black")
        ax.text(dc + 0.3, dr - 0.3, f"S{idx}", color="white", weight="bold", fontsize=8)

    if trajectory and len(trajectory) > 1:
        ax.plot(
            [p[1] for p in trajectory],
            [p[0] for p in trajectory],
            color="#00e676",
            linewidth=2.2,
            label="Route",
        )

    for cell, color, label, symbol, marker, size in (
        (agent_pos, "#267df1", "Courier", "C", "o", 10),
        (rival_pos, "#cf343e", instance.adversary.title(), "R", "X", 11),
    ):
        if cell is None:
            continue
        row, col = cell
        ax.plot(col, row, marker="o" if large_avatars else marker, color=color,
                markersize=19 if large_avatars else size, markeredgecolor="white", label=label, zorder=6)
        if large_avatars:
            ax.text(col, row, symbol, ha="center", va="center", color="white",
                    weight="bold", fontsize=11, zorder=7)

    ax.set_title(title, fontsize=11, weight="bold")
    ax.legend(loc="upper right", fontsize=8)
    fig.text(0.5, 0.01, stamp_text, ha="center", va="bottom", fontsize=7.5, color="#555555")
    plt.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


class UISimSession:
    """Execute the selected route, or run a reactive agent when no plan is supplied."""

    def __init__(
        self,
        instance: Instance,
        enable_rival: bool = False,
        window_radius: int = 4,
        *,
        plan: Optional[List[int]] = None,
        algo: str = "astar",
        heuristic: str = "own",
        depth_limit: int = 100,
    ):
        self.instance = instance
        self.world = GridWorld(instance)
        self.twists = build_twist_stack(instance, self.world)
        self.enable_rival = enable_rival
        self.window_radius = int(window_radius)
        self.env = DeliveryEnv(
            world=self.world,
            twists=self.twists,
            slip_p=instance.slip_probability,
            seed=instance.seed,
            enable_rival=enable_rival,
            rival_depth=int(instance.adversary_search_depth),
        )
        self.agent = None
        if plan is None:
            self.agent = HybridAgent(
                instance,
                world=self.world,
                twists=self.twists,
                window_radius=self.window_radius,
                tactical_depth=min(3, int(instance.adversary_search_depth)),
            )
        self._moves = deque(plan or ())
        self._algo = algo
        self._heuristic = heuristic
        self._depth_limit = depth_limit
        self._route_replans = 0
        self.failure_reason: Optional[str] = None
        self.trajectory: List[Tuple[int, int]] = [self.env.agent_pos]
        self.event_log: List[Dict[str, Any]] = []

    @property
    def replans(self) -> int:
        return self.agent.replan_counts.total_replans() if self.agent is not None else self._route_replans

    @property
    def finished(self) -> bool:
        return self.env.is_done() or self.env.captured or self.failure_reason is not None

    def _replan_route(self) -> None:
        self._route_replans += 1
        state = (*self.env.agent_pos, self.env.delivered_mask, self.env.extra_state)
        problem = DeliveryProblem(self.world, twist_stack=self.twists, initial_state=state)
        result = _search_ui_problem(
            problem, self._algo, self._heuristic, self._depth_limit,
            Limits(max_expanded=200_000, max_time_seconds=15.0),
        )
        if result.status == SearchStatus.SUCCESS and result.plan:
            self._moves = deque(result.plan)
        else:
            self.failure_reason = f"Replanning stopped with {result.status.value}: {result.failure_reason or 'no remaining route'}"

    def step_once(self) -> Dict[str, Any]:
        """Executes a single Sense-Reason-Act step (+ rival move if enabled)."""
        if self.finished:
            return {"done": self.env.is_done(), "failure_reason": self.failure_reason}

        if self.agent is not None:
            action, rationale = self.agent.choose_action(self.env.get_percept())
        elif self._moves:
            action, rationale = self._moves.popleft(), f"Following {self._algo.upper()} route"
        else:
            self.failure_reason = "The route ended before all deliveries were complete."
            return {"done": False, "failure_reason": self.failure_reason}
        row, col = self.env.agent_pos
        if action == TELEPORT:
            expected = self.twists.tunnel_exit((row, col), self.world)
        else:
            dr, dc = ACTION_DELTAS[action]
            expected = (row + dr, col + dc)
        _, step_cost, ev = self.env.step(action)
        self.trajectory.append(self.env.agent_pos)

        rival_act = None
        if self.enable_rival and not self.env.is_done() and not self.env.captured:
            rival_act = self.env.step_rival()

        if self.agent is None and not self.finished and (ev.get("slipped") or self.env.agent_pos != expected):
            cause = "slip" if ev.get("slipped") else "route deviation"
            self._replan_route()
            rationale = f"Replanned after {cause}" if not self.failure_reason else f"Replan failed after {cause}"

        entry = {
            "step": self.env.step_count,
            "action": ACTION_NAMES.get(action, str(action)),
            "pos": list(self.env.agent_pos),
            "slipped": bool(ev.get("slipped", False)),
            "cost": float(step_cost),
            "total_cost": float(self.env.total_cost),
            "rival_pos": list(self.env.rival_pos) if self.env.rival_pos else None,
            "rival_action": ACTION_NAMES.get(rival_act, "-") if rival_act is not None else "-",
            "rationale": rationale,
            "replans": self.replans,
            "captured": self.env.captured,
            "done": self.env.is_done(),
        }
        self.event_log.append(entry)
        return entry

    def play_all(
        self,
        max_steps: int = 120,
        on_step: Optional[Any] = None,
    ) -> List[Dict[str, Any]]:
        """Runs until done, captured, or max_steps, invoking optional on_step(self, entry) callback."""
        while not self.finished and self.env.step_count < max_steps:
            entry = self.step_once()
            if on_step is not None:
                on_step(self, entry)
        return self.event_log


def run_ui_rival_game(
    instance: Instance,
    window_radius: int = 4,
    use_tuned_weights: bool = True,
    max_steps: int = 150,
    on_step: Optional[Any] = None,
) -> Dict[str, Any]:
    """Plays a full adversarial game against the assigned Chaser rival using HybridAgent."""
    import json
    from pathlib import Path
    from delivery.game.evaluation import EvalWeights, make_default_evaluator
    from delivery.game.window import WindowGame, compute_canonical_baseline

    world = GridWorld(instance)
    twists = build_twist_stack(instance, world)
    c_star, l_star, _ = compute_canonical_baseline(instance, world=world, twists=twists)

    weights = EvalWeights()
    tuned_path = Path(__file__).resolve().parent.parent.parent / "config" / "tuned_weights.json"
    if use_tuned_weights and tuned_path.exists():
        with open(tuned_path, "r", encoding="utf-8") as f:
            w = json.load(f).get("weights", {})
        weights = EvalWeights(
            w_delivered=float(w.get("w_delivered", 350.0)),
            w_remaining_route=float(w.get("w_remaining_route", -300.0)),
            w_rival_dist=float(w.get("w_rival_dist", 180.0)),
            w_mobility=float(w.get("w_mobility", 70.0)),
            w_cost_margin=float(w.get("w_cost_margin", 50.0)),
        )

    env = DeliveryEnv(
        world=world,
        twists=twists,
        slip_p=instance.slip_probability,
        seed=instance.seed,
        enable_rival=True,
        rival_depth=int(instance.adversary_search_depth),
    )
    game = WindowGame(
        instance,
        world=world,
        twists=twists,
        window_radius=window_radius,
        c_star=c_star,
        l_star=l_star,
    )
    evaluator = make_default_evaluator(game, weights=weights)
    agent = HybridAgent(
        instance,
        world=world,
        twists=twists,
        window_radius=window_radius,
        tactical_depth=min(3, int(instance.adversary_search_depth)),
        eval_fn=evaluator,
        c_star=c_star,
        l_star=l_star,
    )

    trajectory: List[Tuple[int, int]] = [env.agent_pos]
    rival_trajectory = [env.rival_pos]
    failure_reason: Optional[str] = None
    agent.reset()

    for _ in range(max_steps):
        if env.is_done() or env.captured:
            break
        percept = env.get_percept()
        action, _ = agent.choose_action(percept)
        env.step(action)
        trajectory.append(env.agent_pos)

        if env.captured:
            failure_reason = "CAPTURED_BY_RIVAL"
        elif not env.is_done():
            env.step_rival()
            if env.captured:
                failure_reason = "CAPTURED_BY_RIVAL"
        rival_trajectory.append(env.rival_pos)

        if on_step is not None:
            on_step(env, trajectory, agent)

    if not env.is_done() and not env.captured and failure_reason is None:
        failure_reason = "STEP_CAP_EXCEEDED"

    if env.is_done() and not env.captured:
        outcome = "WIN"
    elif env.captured or failure_reason == "CAPTURED_BY_RIVAL":
        outcome = "LOSS (CAPTURED)"
    else:
        outcome = f"DRAW ({failure_reason or 'STEP_CAP'})"

    return {
        "outcome": outcome,
        "success": bool(env.is_done() and not env.captured),
        "total_cost": float(env.total_cost),
        "total_steps": int(env.step_count),
        "trajectory": trajectory,
        "rival_trajectory": rival_trajectory,
        "rival_pos": env.rival_pos,
        "delivered_mask": env.delivered_mask,
        "replans": agent.replan_counts.to_dict(),
        "tactical_moves": agent.tactical_moves,
        "strategic_moves": agent.strategic_moves,
    }


def get_provider_status() -> Dict[str, Any]:
    """Returns sanitized LLM provider status without exposing API keys."""
    import os
    from pathlib import Path
    from dotenv import load_dotenv

    from delivery.llm.client import PROVIDER_BY_BASE_URL

    load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env", override=False)
    has_groq = bool(os.environ.get("GROQ_API_KEY"))
    has_openai = bool(os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"))
    provider = "groq" if (has_groq and not has_openai) else ("openai-compat" if has_openai else "unconfigured")
    provider = PROVIDER_BY_BASE_URL.get(os.environ.get("LLM_BASE_URL", "").rstrip("/"), provider)
    model = os.environ.get("LLM_MODEL") or ("openai/gpt-oss-120b" if provider == "groq" else "gpt-4o-mini")
    return {
        "provider": provider,
        "model": model,
        "key_configured": has_groq or has_openai,
    }


def run_ui_dispatcher(
    instance: Instance,
    request_text: str,
    llm_mode: str = "replay",
    use_validation: bool = True,
    client_override: Any = None,
    on_route: Optional[Callable[[DispatcherRoute], None]] = None,
    enable_rival: bool = False,
) -> Dict[str, Any]:
    """Executes the validated ReAct LLM dispatcher for the UI Dispatcher tab."""
    from delivery.llm.client import MockClient, OpenAICompatibleClient, ReplayClient
    from delivery.llm.react import run_react_dispatcher
    from delivery.llm.validation import ArgumentValidator

    world = GridWorld(instance)
    twists = build_twist_stack(instance, world)
    toolbox = DispatcherToolbox(
        instance=instance, world=world, twists=twists, on_route=on_route, enable_rival=enable_rival,
    )
    validator = ArgumentValidator(instance) if use_validation else None

    if client_override is not None:
        client = client_override
    elif llm_mode == "live":
        client = OpenAICompatibleClient()
    elif llm_mode == "mock":
        client = MockClient(
            responses=[
                {
                    "content": "Reason: Computing optimal route via A* with own heuristic.",
                    "tool_calls": [{"id": "ui_1", "function": {"name": "plan_route", "arguments": '{"algorithm": "astar", "heuristic": "own"}'}}],
                },
                "Reason: Route tool completed.\nFINAL_ANSWER: {}",
            ]
        )
    else:
        client = ReplayClient()

    res = run_react_dispatcher(
        request_text=request_text,
        client=client,
        toolbox=toolbox,
        request_id="UI-DISPATCH",
        max_steps=6,
        validator=validator,
        bypass_cache=(llm_mode == "live"),
    )
    if client_override is None and llm_mode == "mock":
        observation = next(
            (step.observation for step in res.steps if step.tool_name == "plan_route" and step.observation),
            {},
        )
        status = observation.get("status", "FAILED")
        if status == "SUCCESS":
            moves = observation["route_summary"]["num_actions"]
            message = f"Sample A* route found in {moves} moves at a cost of {observation['cost']:.1f}."
        else:
            reasons = ", ".join(observation.get("reason_codes", []))
            message = f"The sample A* search returned {status}. {reasons}".rstrip()
        res.final_payload = {"status": status, "message": message}
        res.final_answer = message
    return res.to_dict()

