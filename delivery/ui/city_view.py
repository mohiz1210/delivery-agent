"""Bridge the Streamlit dashboard to the local Three.js city viewer."""

from pathlib import Path

import matplotlib.pyplot as plt
from streamlit.components.v1 import declare_component

from delivery.ui.backend import render_map_figure
from delivery.world.grid import TERRAIN_NAMES


_city_component = declare_component(
    "delivery_city_3d",
    path=str(Path(__file__).with_name("viewer") / "dist"),
)


def _point(value):
    return None if value is None else [int(coordinate) for coordinate in value]


def render_city_view(
    ui, instance, *, key, view, title, stamp_text,
    agent_pos=None, rival_pos=None, trajectory=None, planned_route=None, rival_trajectory=None,
    delivered_mask=0, route_kind="executed", frame=None, replay=True, autoplay_from=None, delay_ms=0,
    large_avatars=False,
):
    """Render a route or replay without modifying planner or simulation state."""
    path = list(trajectory) if trajectory is not None else []
    if view == "2D map":
        figure = render_map_figure(
            instance, agent_pos=agent_pos, rival_pos=rival_pos,
            trajectory=path[:frame + 1] if frame is not None else path,
            delivered_mask=delivered_mask, title=title, stamp_text=stamp_text,
            large_avatars=large_avatars,
        )
        ui.pyplot(figure)
        plt.close(figure)
        return

    if frame is None:
        frame = 0 if route_kind == "planned" else max(0, len(path) - 1)
    _city_component(
        scene={
            "city": {
                "id": instance.id,
                "grid": instance.grid.tolist(),
                "start": _point(instance.start),
                "stops": [_point(stop) for stop in instance.delivery_stops],
                "costs": [int(instance.terrain_cost[name]) for name in TERRAIN_NAMES.values()],
            },
            "title": title,
            "stamp": stamp_text,
            "route": [_point(cell) for cell in path],
            "planned_route": [_point(cell) for cell in (planned_route or ())],
            "rival_route": [_point(cell) for cell in (rival_trajectory or ())],
            "agent": _point(agent_pos),
            "rival": _point(rival_pos),
            "delivered_mask": int(delivered_mask),
            "route_kind": route_kind,
            "frame": frame,
            "replay": replay,
            "autoplay_from": autoplay_from,
            "delay_ms": delay_ms,
            "large_avatars": large_avatars,
        },
        key=key,
    )
