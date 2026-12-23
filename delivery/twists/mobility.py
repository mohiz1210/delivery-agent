"""Deterministic tunnel placement and wind exposure rules."""

import numpy as np

from delivery.twists.base import BaseTwist


class TeleportTunnelsTwist(BaseTwist):
    """One bidirectional tunnel between distant road cells."""

    def __init__(self, enabled=True):
        super().__init__("teleport_tunnels", "Teleport Tunnels", enabled)
        self.portals = {}

    def initialize(self, instance, world):
        roads = [tuple(map(int, pos)) for pos in np.argwhere(world.grid == 0)]
        if len(roads) < 2:
            roads = [tuple(map(int, pos)) for pos in np.argwhere(world.passable)]
        if len(roads) >= 2:
            first = roads[instance.seed % len(roads)]
            second = max(roads, key=lambda pos: abs(pos[0] - first[0]) + abs(pos[1] - first[1]))
            self.portals = {first: second, second: first}

    def to_dict(self):
        return {**super().to_dict(), "portals": [(a, b) for a, b in self.portals.items() if a < b]}

    def get_tool_spec(self):
        return {"name": "list_tunnels", "description": "List paired tunnel coordinates.",
                "parameters": {"type": "object", "properties": {}}}

    def execute_tool(self, args, world, state):
        return {"portals": self.to_dict()["portals"]}


class WindDriftTwist(BaseTwist):
    """Exposed grass and fords have an eastward gust and a nominal steering cost."""

    surcharge = 1.0

    def __init__(self, drift_probability=0.15, enabled=True):
        super().__init__("wind_drift", "Wind Drift", enabled)
        self.drift_probability = drift_probability

    def initialize(self, instance, world):
        pass

    def exposed(self, pos, action, world):
        return action in (0, 2, 3) and world.grid[pos] in (1, 3)

    def modify_transition_cost(self, from_pos, action_idx, to_pos, base_cost, state_extra, world):
        return base_cost + self.surcharge if self.exposed(from_pos, action_idx, world) else base_cost

    def to_dict(self):
        return {**super().to_dict(), "drift_probability": self.drift_probability, "surcharge": self.surcharge}

    def get_tool_spec(self):
        return {"name": "inspect_wind", "description": "Read wind exposure and drift rules.",
                "parameters": {"type": "object", "properties": {}}}

    def execute_tool(self, args, world, state):
        return {"direction": "east", "exposed_terrains": ["grass", "ford"],
                "drift_probability": self.drift_probability, "surcharge": self.surcharge}
