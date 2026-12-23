"""Base classes and TwistStack composition engine (§7.2).

Composes enabled twists in deterministic order and delegates hooks selectively
to twists implementing the corresponding capability protocols.
"""

from __future__ import annotations

import abc
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import matplotlib.pyplot as plt
import numpy as np

from delivery.twists.protocols import (
    CostModifier,
    LLMToolProvider,
    PerceptionModifier,
    RelaxationProvider,
    Renderer,
    StateExtension,
    TransitionModifier,
    Twist,
)


class BaseTwist(abc.ABC):
    """Abstract base class for all city twists."""

    def __init__(self, name: str, title: str, enabled: bool = True):
        self.name = name
        self.title = title
        self.enabled = enabled

    @abc.abstractmethod
    def initialize(self, instance: Any, world: Any) -> None:
        """Initializes twist parameters from instance seed and world geometry."""
        pass

    def to_dict(self) -> Dict[str, Any]:
        """Default serialization of twist state."""
        return {
            "name": self.name,
            "title": self.title,
            "enabled": self.enabled,
        }


class RelaxedGraph:
    """Provides relaxed directed edges for admissible heuristic calculations."""

    def __init__(self, world: Any, stack: "TwistStack"):
        self.world = world
        self.stack = stack
        self.providers = tuple(twist for twist in stack.twists if isinstance(twist, RelaxationProvider))

    def get_edges(self, u: int, reverse: bool = False) -> List[Tuple[int, float]]:
        """Returns relaxed transitions from/to node u with lower-bound transition costs."""
        # Check if any enabled twist provides custom relaxed edges
        for twist in self.providers:
            if twist.enabled:
                edges = twist.get_relaxed_edges(u, self.world, reverse=reverse)
                break
        else:
            edges = []
            for direction in range(4):
                v = self.world.neighbor_table[u, direction]
                if v != -1:
                    cost = (float(self.world.cost_map[self.world.rc(u)]) if reverse
                            else float(self.world.move_cost_table[u, direction]))
                    edges.append((v, cost))
        if self.stack.portals:
            pos = self.world.rc(u)
            exit_pos = self.stack.tunnel_exit(pos, self.world)
            if exit_pos is not None:
                entry_cost = float(self.world.cost_map[pos if reverse else exit_pos])
                edges.append((self.world.idx(*exit_pos), entry_cost))
        return edges


class TwistStack:
    """Manages and composes active twists in fixed registry order."""

    def __init__(self, twists: Sequence[Twist]):
        self.twists: List[Twist] = list(twists)
        self._validate_conflicts()
        self._transitions = tuple(twist for twist in self.twists if isinstance(twist, TransitionModifier))
        self._costs = tuple(twist for twist in self.twists if isinstance(twist, CostModifier))
        self.portals = next((twist.portals for twist in self.twists
                             if twist.enabled and twist.name == "teleport_tunnels"), {})
        self.wind = next((twist for twist in self.twists if twist.enabled and twist.name == "wind_drift"), None)
        self._state_extensions = tuple(
            twist for twist in self.twists if twist.enabled and isinstance(twist, StateExtension)
        )
        self.extra_names = tuple(name for twist in self._state_extensions for name in twist.extra_state_names())

    def tunnel_exit(self, pos, world):
        exit_pos = self.portals.get(pos)
        if exit_pos is not None and all(world.in_bounds(*cell) and world.passable[cell] for cell in (pos, exit_pos)):
            return exit_pos
        return None

    def _validate_conflicts(self) -> None:
        """Validates that enabled twists do not violate compatibility rules."""
        enabled_names = {t.name for t in self.twists if t.enabled}
        # Example validation: checks are extensible
        if len(enabled_names) < len([t for t in self.twists if t.enabled]):
            raise ValueError("Duplicate twists detected in TwistStack!")

    def initial_extra_state(self, world: Any) -> Tuple[Any, ...]:
        """Builds the combined initial extra state tuple."""
        extra: List[Any] = []
        for twist in self._state_extensions:
            if twist.enabled:
                extra.extend(twist.initial_extra_state(world))
        return tuple(extra)

    def unpack_extra(self, extra_tuple: Tuple[Any, ...]) -> Dict[str, Any]:
        """Unpacks flat extra state tuple into named dictionary."""
        return dict(zip(self.extra_names, extra_tuple))

    def pack_extra(self, extra_dict: Dict[str, Any]) -> Tuple[Any, ...]:
        """Packs named extra dictionary back into ordered tuple."""
        return tuple(extra_dict[name] for name in self.extra_names)

    def is_action_legal(
        self,
        from_pos: Tuple[int, int],
        action_idx: int,
        to_pos: Tuple[int, int],
        extra_tuple: Tuple[Any, ...],
        world: Any,
    ) -> bool:
        """Checks if transition is permitted across all enabled transition modifiers."""
        extra_dict = self.unpack_extra(extra_tuple) if self.extra_names else {}
        for twist in self._transitions:
            if twist.enabled and not twist.is_action_legal(from_pos, action_idx, to_pos, extra_dict, world):
                return False
        return True

    def compute_step_cost(
        self,
        from_pos: Tuple[int, int],
        action_idx: int,
        to_pos: Tuple[int, int],
        base_cost: float,
        extra_tuple: Tuple[Any, ...],
        world: Any,
    ) -> float:
        """Computes step cost after applying all active cost modifiers (must be > 0)."""
        extra_dict = self.unpack_extra(extra_tuple) if self.extra_names else {}
        cost = base_cost
        for twist in self._costs:
            if twist.enabled:
                cost = twist.modify_transition_cost(from_pos, action_idx, to_pos, cost, extra_dict, world)
        if cost <= 0:
            raise ValueError(f"Twist modified cost to non-positive value ({cost})! Violates D3/D15.")
        return cost

    def update_extra_state(
        self,
        extra_tuple: Tuple[Any, ...],
        action_idx: int,
        from_pos: Tuple[int, int],
        to_pos: Tuple[int, int],
        world: Any,
    ) -> Tuple[Any, ...]:
        """Computes updated extra state variables across all stateful twists."""
        if not self.extra_names:
            return ()
        extra_dict = self.unpack_extra(extra_tuple)
        for twist in self._state_extensions:
            if twist.enabled:
                extra_dict = twist.update_extra_state(extra_dict, action_idx, from_pos, to_pos, world)
        return self.pack_extra(extra_dict)

    def relaxed_graph(self, world: Any) -> RelaxedGraph:
        """Returns the composed relaxed graph for admissible distance/heuristic computation."""
        return RelaxedGraph(world, self)

    def render_overlays(self, ax: plt.Axes, world: Any, state: Optional[Any] = None) -> None:
        """Renders visual overlays for all active twists implementing Renderer."""
        for twist in self.twists:
            if twist.enabled and isinstance(twist, Renderer):
                twist.render_overlay(ax, world, state=state)

    def get_llm_tool_specs(self) -> List[Dict[str, Any]]:
        """Collects LLM tool specifications across all active twists."""
        specs = []
        for twist in self.twists:
            if twist.enabled and isinstance(twist, LLMToolProvider):
                specs.append(twist.get_tool_spec())
        return specs
