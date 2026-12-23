"""Streamlit Interactive Dashboard for the Autonomous Delivery Agent (§7.7, M10.1).

Run with:
    streamlit run delivery/ui/app.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

# Ensure project root is on sys.path when invoked via `streamlit run delivery/ui/app.py`
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

from delivery.control.dashboard import control_tower
from delivery.instance import get_canonical_instance
from delivery.overrides import apply_overrides, parse_cli_overrides
from delivery.sim.env import DeliveryEnv
from delivery.stamp import STAMP, ui_footer, ui_header
from delivery.ui.city_view import render_city_view
from delivery.ui.backend import (
    UISimSession,
    build_configured_instance,
    compute_config_hash,
    get_provider_status,
    render_map_figure,
    run_ui_dispatcher,
    run_ui_plan,
    run_ui_rival_game,
)
from delivery.world.grid import GridWorld

st.set_page_config(page_title="CS-370 Delivery Agent", layout="wide")
DISPLAY_NAMES = STAMP
ALGORITHM_NAMES = {
    "astar": "A*",
    "ucs": "Uniform-cost search",
    "greedy": "Greedy best-first",
    "bfs": "Breadth-first search",
    "dls": "Depth-limited search",
    "ids": "Iterative deepening",
}
HEURISTIC_NAMES = {"own": "Custom delivery estimate", "b2": "Farthest stop",
                   "b1": "Nearest stop", "zero": "No estimate"}
SEARCH_STATUS = {
    "SUCCESS": "Route found", "NODELIMIT": "Search budget reached", "TIMEOUT": "Time limit reached",
    "CUTOFF": "Depth limit reached", "MEMORYLIMIT": "Memory limit reached", "FAILED": "No route found",
}


def _init_session_state() -> None:
    if "plan_cache" not in st.session_state:
        st.session_state["plan_cache"] = {}
    if "active_plan" not in st.session_state:
        st.session_state["active_plan"] = None
    if "active_config_hash" not in st.session_state:
        st.session_state["active_config_hash"] = None
    if "sim_session" not in st.session_state:
        st.session_state["sim_session"] = None
    if "sim_config_hash" not in st.session_state:
        st.session_state["sim_config_hash"] = None


def main() -> None:
    _init_session_state()
    ui_header(st, text=DISPLAY_NAMES)
    st.title("Smart City Delivery")

    base_inst = get_canonical_instance()
    rival_name = base_inst.adversary.capitalize()

    # Sidebar Controls (validated via delivery.overrides)
    with st.sidebar:
        st.header("Delivery settings")
        city_view = st.radio("City view", ("3D city", "2D map"), horizontal=True)
        algo = st.selectbox("Routing algorithm", list(ALGORITHM_NAMES), format_func=ALGORITHM_NAMES.get)
        slip_percent = st.slider(
            "Chance of a slip", 0, 60, round(base_inst.slip_probability * 100), format="%d%%",
            help="A slip can change the courier's movement during delivery. Set it to 0% to follow the plan exactly.",
        )
        slip_p = slip_percent / 100
        with st.expander("Search options"):
            heuristic = st.selectbox("Route estimate", list(HEURISTIC_NAMES), format_func=HEURISTIC_NAMES.get,
                                     help="Used by A* and Greedy best-first search.")
            depth_limit = st.slider("Depth limit", 5, 150, 80, 5,
                                    help="Used by Depth-limited search and Iterative deepening.")

        with st.expander("Depot and delivery stops"):
            start_r = st.number_input("Depot row", min_value=0, max_value=base_inst.n - 1, value=int(base_inst.start[0]))
            start_c = st.number_input("Depot column", min_value=0, max_value=base_inst.n - 1, value=int(base_inst.start[1]))
            stops_text = st.text_input("Stop coordinates", value="; ".join(
                f"{row},{col}" for row, col in base_inst.delivery_stops
            ), help="Enter each stop as row,column. Separate stops with semicolons.")
        with st.expander("Terrain costs"):
            terrain_costs = {
                terrain: int(st.number_input(terrain.title(), min_value=1, value=cost, key=f"cost_{terrain}"))
                for terrain, cost in base_inst.terrain_cost.items()
            }

        with st.expander("City rules"):
            active_twists = [
                name for name in (*base_inst.twists, "fragile_parcel_protected")
                if st.checkbox(name.replace("_", " ").title(), value=True, key=f"twist_{name}")
            ]

        with st.expander("Rival and simulation"):
            st.caption(f"Assigned rival · {rival_name}")
            rival_depth = st.slider("Rival lookahead", 1, 6, int(base_inst.adversary_search_depth))
            window_radius = st.slider("Rival detection radius", 2, 8, 4)
            seed_str = st.text_input("Simulation seed", value=str(base_inst.seed),
                                     help="Use the same seed to repeat the same random events.")
        try:
            seed = int(seed_str.strip())
            if seed < 0:
                raise ValueError("Seed must be non-negative.")
        except ValueError:
            st.sidebar.error("Enter a non-negative whole number. The simulation is using the assigned seed.")
            seed = int(base_inst.seed)

    try:
        stops = parse_cli_overrides([f"delivery_stops={stops_text}"])["delivery_stops"]
        inst = build_configured_instance(
            slip_probability=slip_p,
            start=(int(start_r), int(start_c)),
            stops=stops,
            twists=active_twists,
            rival_depth=int(rival_depth),
            seed=int(seed),
        )
        inst = apply_overrides(inst, {"terrain_cost": terrain_costs})
    except (ValueError, TypeError, KeyError) as err:
        st.error(f"Invalid override configuration: {err}")
        ui_footer(st, text=DISPLAY_NAMES)
        return

    cfg = {
        "algo": algo,
        "heuristic": heuristic,
        "depth_limit": depth_limit,
        "slip_p": slip_p,
        "start": [int(start_r), int(start_c)],
        "delivery_stops": stops,
        "terrain_cost": terrain_costs,
        "twists": active_twists,
        "rival_depth": rival_depth,
        "window_radius": window_radius,
        "seed": int(seed),
    }
    cfg_hash = compute_config_hash(cfg)
    city_cfg = {key: value for key, value in cfg.items() if key not in {"algo", "heuristic", "depth_limit"}}
    city_hash = compute_config_hash(city_cfg)
    if st.session_state.get("city_config_hash") != city_hash:
        st.session_state["city_config_hash"] = city_hash
        st.session_state.pop("game_result", None)
        st.session_state.pop("llm_result", None)
        st.session_state.pop("llm_route", None)

    # Tabs (every tab renders stamp)
    tab_plan, tab_game, tab_llm, tab_tower = st.tabs(
        ["1. Planning & Execution", "2. Rival Game", "3. LLM Dispatcher", "4. Control Tower"]
    )

    with tab_plan:
        st.caption(f"Tab Stamp: {DISPLAY_NAMES}")

        # Invalidate stale sim session when sidebar config changes
        if st.session_state["sim_config_hash"] != cfg_hash:
            st.session_state["sim_session"] = None
            st.session_state["sim_config_hash"] = cfg_hash
            st.session_state.pop("execution_autoplay", None)

        col_map, col_info = st.columns([1.2, 1.0])
        with col_map:
            map_placeholder = st.empty()
            sim_sess = st.session_state["sim_session"]
            plan_data = st.session_state["plan_cache"].get(cfg_hash)
            planned = plan_data["trajectory"] if plan_data else None
            with map_placeholder.container():
                if sim_sess is not None:
                    render_city_view(
                        st, inst, key="planning_city", view=city_view, title="Route Execution",
                        agent_pos=sim_sess.env.agent_pos, rival_pos=sim_sess.env.rival_pos,
                        trajectory=sim_sess.trajectory, planned_route=planned,
                        delivered_mask=sim_sess.env.delivered_mask, stamp_text=DISPLAY_NAMES,
                        autoplay_from=st.session_state.pop("execution_autoplay", None),
                        delay_ms=st.session_state.get("execution_delay", 40),
                        large_avatars=True,
                    )
                else:
                    render_city_view(
                        st, inst, key="planning_city", view=city_view,
                        title=(f"{'A*' if plan_data.get('fallback_from') else ALGORITHM_NAMES[algo]} route"
                               if planned else "Delivery City"),
                        agent_pos=inst.start, trajectory=planned, route_kind="planned", stamp_text=DISPLAY_NAMES,
                        large_avatars=True,
                    )

        with col_info:
            st.subheader("Plan a route")
            st.caption(f"{ALGORITHM_NAMES[algo]} · {len(inst.delivery_stops)} delivery stops")
            if st.button("Plan route", type="primary"):
                with st.spinner("Planning route…"):
                    res = run_ui_plan(
                        inst, algo=algo, heuristic=heuristic, depth_limit=depth_limit, fallback_on_limit=True,
                    )
                st.session_state["plan_cache"][cfg_hash] = res
                st.session_state["active_config_hash"] = cfg_hash
                st.session_state["sim_session"] = None
                st.rerun()

            plan_data = st.session_state["plan_cache"].get(cfg_hash)
            if plan_data:
                if plan_data["success"]:
                    fallback_from = plan_data.get("fallback_from")
                    if fallback_from:
                        status = SEARCH_STATUS.get(fallback_from["status"], "Search limit reached")
                        st.info(f"{fallback_from['algorithm']} · {status}. A* found the route shown.")
                    else:
                        st.success(f"{ALGORITHM_NAMES[algo]} found a route.")
                    c1, c2 = st.columns(2)
                    c1.metric("Planned cost", f"{plan_data['cost']:,.1f}", border=True)
                    c2.metric("Planned moves", plan_data["length"], border=True,
                              help="The number of moves on the route assuming no slips.")
                else:
                    status = SEARCH_STATUS.get(plan_data["status"], "No route found")
                    st.warning(f"{status}. Choose another algorithm or adjust the city settings to try again.")
                with st.expander("Search statistics"):
                    if not plan_data["success"] and plan_data["failure_reason"]:
                        st.write(plan_data["failure_reason"])
                    if plan_data.get("fallback_from"):
                        original = plan_data["fallback_from"]
                        st.write(f"{original['algorithm']} checked {original['expanded']:,} states "
                                 f"in {original['duration_s']:.2f} seconds before switching to A*.")
                    st.write(f"States checked: **{plan_data['expanded']:,}** · "
                             f"Generated: {plan_data['generated']:,} · "
                             f"Peak stored: {plan_data['peak_stored']:,} · "
                             f"Time: {plan_data['duration_s']:.2f} seconds")
            else:
                st.caption("Plan a route to see the courier’s path on the map.")

            st.divider()
            st.subheader("Run the delivery")
            if slip_percent:
                st.caption(f"Slip chance is {slip_percent}%. The courier replans after a deviation, "
                           "so the delivery can take more moves than planned.")
            else:
                st.caption("Slips are off. The courier follows the planned route.")
            b1, b2, b3 = st.columns(3)
            can_run = (plan_data is None or plan_data["success"]) and (sim_sess is None or not sim_sess.finished)
            step_clicked = b1.button("Step", disabled=not can_run)
            play_clicked = b2.button("Play", disabled=not can_run)
            with st.expander("Playback speed"):
                anim_delay_ms = st.slider("Time between moves (ms)", 0, 500, 80, 10, key="execution_delay")
            if (step_clicked or play_clicked) and st.session_state["sim_session"] is None:
                if plan_data is None:
                    with st.spinner("Planning route…"):
                        plan_data = run_ui_plan(
                            inst, algo=algo, heuristic=heuristic, depth_limit=depth_limit, fallback_on_limit=True,
                        )
                    st.session_state["plan_cache"][cfg_hash] = plan_data
                    st.session_state["active_config_hash"] = cfg_hash
                if not plan_data["success"]:
                    st.rerun()
                used_fallback = "fallback_from" in plan_data
                st.session_state["sim_session"] = UISimSession(
                    inst, plan=plan_data["plan"], algo="astar" if used_fallback else algo,
                    heuristic="own" if used_fallback else heuristic, depth_limit=depth_limit,
                )
                st.session_state["execution_paused"] = False
            if step_clicked:
                st.session_state["sim_session"].step_once()
                st.rerun()
            if b3.button("Reset", disabled=st.session_state["sim_session"] is None):
                st.session_state["sim_session"] = None
                st.rerun()

            sim_stats_placeholder = st.empty()
            sim_log_placeholder = st.empty()

            if play_clicked:
                sess = st.session_state["sim_session"]
                start_frame = sess.env.step_count

                def _on_sim_step(s: UISimSession, _entry: dict) -> None:
                    live_fig = render_map_figure(
                        inst,
                        agent_pos=s.env.agent_pos,
                        rival_pos=s.env.rival_pos,
                        trajectory=s.trajectory,
                        delivered_mask=s.env.delivered_mask,
                        title=f"Live Execution ({inst.id} | Step {s.env.step_count})",
                        stamp_text=DISPLAY_NAMES,
                        large_avatars=True,
                    )
                    map_placeholder.pyplot(live_fig)
                    plt.close(live_fig)
                    sim_stats_placeholder.write(
                        f"**Actual moves:** {s.env.step_count} | **Actual cost:** {s.env.total_cost:.1f} | "
                        f"**Delivered:** {s.env.delivered_mask.bit_count()}/{len(inst.delivery_stops)} | "
                        f"**Replans:** {s.replans}"
                    )
                    sim_log_placeholder.dataframe(s.event_log[-8:], width="stretch")
                    if anim_delay_ms > 0:
                        time.sleep(anim_delay_ms / 1000.0)

                # Allow room for detours while keeping each playback bounded.
                move_budget = max(120, 4 * plan_data["length"] + 20)
                sess.play_all(
                    max_steps=start_frame + move_budget,
                    on_step=_on_sim_step if city_view == "2D map" and anim_delay_ms else None,
                )
                st.session_state["execution_paused"] = not sess.finished
                if city_view == "3D city" or not anim_delay_ms:
                    if city_view == "3D city" and anim_delay_ms and sess.env.step_count > start_frame:
                        st.session_state["execution_autoplay"] = start_frame
                    st.rerun()

            sim_sess = st.session_state["sim_session"]
            if sim_sess is not None:
                delivered_count = sim_sess.env.delivered_mask.bit_count()
                st.progress(delivered_count / len(inst.delivery_stops),
                            text=f"{delivered_count} of {len(inst.delivery_stops)} deliveries completed")
                sim_stats_placeholder.write(
                    f"**Actual moves:** {sim_sess.env.step_count} | **Actual cost:** {sim_sess.env.total_cost:.1f} | "
                    f"**Replans:** {sim_sess.replans}"
                )
                if sim_sess.env.is_done():
                    st.success("Delivery complete.")
                elif sim_sess.failure_reason:
                    st.warning(sim_sess.failure_reason)
                elif st.session_state.get("execution_paused"):
                    st.info("Playback reached its move limit. Select Play to continue.")
                if sim_sess.event_log:
                    with st.expander("Recent moves"):
                        st.dataframe(pd.DataFrame(sim_sess.event_log[-10:])[
                            ["step", "action", "pos", "slipped", "total_cost"]
                        ].rename(columns={"step": "Move", "action": "Direction", "pos": "City cell",
                                          "slipped": "Slip", "total_cost": "Total cost"}),
                                     hide_index=True, width="stretch")

        with st.expander("Compare algorithms"):
            st.caption("Run all six on this city with the current search settings. Each row shows the selected algorithm’s own result.")
            comparison_key = compute_config_hash({key: val for key, val in cfg.items() if key != "algo"})
            if st.button("Compare all six"):
                comparison = []
                with st.spinner("Comparing routes on the same city…"):
                    for code, label in ALGORITHM_NAMES.items():
                        result = run_ui_plan(inst, algo=code, heuristic=heuristic, depth_limit=depth_limit)
                        found = result["success"]
                        comparison.append({
                            "Algorithm": label,
                            "Result": SEARCH_STATUS.get(result["status"], "No route found"),
                            "Route cost": f"{result['cost']:,.1f}" if found else "No route",
                            "Moves": str(result["length"]) if found else "No route",
                            "States checked": result["expanded"],
                            "Time (seconds)": round(result["duration_s"], 3),
                        })
                st.session_state["plan_comparison"] = (comparison_key, comparison)
            saved = st.session_state.get("plan_comparison")
            if saved and saved[0] == comparison_key:
                st.dataframe(pd.DataFrame(saved[1]), hide_index=True, width="stretch")

    with tab_game:
        st.caption(f"Tab Stamp: {DISPLAY_NAMES}")
        st.caption("The courier plans a route and looks ahead when the rival gets close.")
        g_col1, g_col2 = st.columns([1.2, 1.0])
        with g_col1:
            game_map_placeholder = st.empty()
        with g_col2:
            st.subheader(f"Adversarial Game vs {rival_name}")
            with st.expander("Game options"):
                use_tuned = st.checkbox("Use the tuned courier strategy", value=True)
                game_delay_ms = st.slider("Time between game moves (ms)", 0, 500, 80, 10)
            play_game_clicked = st.button(f"Play Full Game vs {rival_name}", type="primary")
            game_stats_placeholder = st.empty()

            if play_game_clicked:
                def _on_game_step(env, traj, ag) -> None:
                    g_live_fig = render_map_figure(
                        inst,
                        agent_pos=env.agent_pos,
                        rival_pos=env.rival_pos,
                        trajectory=traj,
                        delivered_mask=env.delivered_mask,
                        title=f"Live Rival Game (Step {env.step_count} | Cost {env.total_cost:.1f})",
                        stamp_text=DISPLAY_NAMES,
                        large_avatars=True,
                    )
                    game_map_placeholder.pyplot(g_live_fig)
                    plt.close(g_live_fig)
                    game_stats_placeholder.write(
                        f"**Step:** {env.step_count} | **Cost:** {env.total_cost:.1f} | "
                        f"**Delivered:** {bin(env.delivered_mask).count('1')}/{len(inst.delivery_stops)} | "
                        f"**Replans:** {ag.replan_counts.total_replans()}"
                    )
                    if game_delay_ms > 0:
                        time.sleep(game_delay_ms / 1000.0)

                st.session_state["game_result"] = run_ui_rival_game(
                    inst,
                    window_radius=window_radius,
                    use_tuned_weights=use_tuned,
                    on_step=_on_game_step if city_view == "2D map" and game_delay_ms else None,
                )

            g_res = st.session_state.get("game_result")
            if g_res:
                st.metric("Game Outcome", g_res["outcome"])
                m1, m2, m3 = st.columns(3)
                m1.metric("Total Cost", f"{g_res['total_cost']:.1f}")
                m2.metric("Steps", g_res["total_steps"])
                m3.metric("Total Replans", g_res["replans"]["total_replans"])
                st.json(g_res["replans"])
        with g_col1:
            g_res = st.session_state.get("game_result")
            if g_res and (city_view == "3D city" or not play_game_clicked or not game_delay_ms):
                with game_map_placeholder.container():
                    render_city_view(
                        st, inst, key="rival_city", view=city_view, title=f"Rival Game Replay ({g_res['outcome']})",
                        agent_pos=g_res["trajectory"][-1], rival_pos=g_res["rival_pos"],
                        trajectory=g_res["trajectory"], rival_trajectory=g_res.get("rival_trajectory"),
                        delivered_mask=g_res["delivered_mask"], stamp_text=DISPLAY_NAMES,
                        autoplay_from=0 if play_game_clicked and game_delay_ms else None,
                        delay_ms=game_delay_ms,
                        large_avatars=True,
                    )
            elif not g_res:
                game_map_placeholder.info(f"Click 'Play Full Game vs {rival_name}' to watch an adversarial episode.")

    with tab_llm:
        st.caption(f"Tab Stamp: {DISPLAY_NAMES}")
        p_status = get_provider_status()
        with st.expander("AI connection"):
            st.write(f"**Provider** {p_status['provider']} · **Model** {p_status['model']}")
            st.caption("API key configured" if p_status["key_configured"] else "Live mode needs an API key.")
        l_col1, l_col2 = st.columns([1.0, 1.5])
        with l_col2:
            dispatcher_map = st.empty()

        def show_dispatcher_city(route=None, *, autoplay=False):
            trajectory = route.trajectory if route is not None else None
            route_kind = route.route_kind if route is not None else "planned"
            rival_trajectory = route.rival_trajectory if route is not None else None
            rival_pos = rival_trajectory[-1] if rival_trajectory else None
            title = "Dispatch City"
            if route is not None:
                title = "Dispatcher Route Preview" if route_kind == "planned" else "Dispatcher Simulation"
            elif enable_rival:
                rival_pos = DeliveryEnv(world=GridWorld(inst), enable_rival=True).rival_pos
            if rival_pos is not None:
                title += f" vs {rival_name}"
            with dispatcher_map.container():
                render_city_view(
                    st, inst, key=f"dispatcher_city_{st.session_state.get('llm_route_revision', 0)}",
                    view=city_view, title=title, stamp_text=DISPLAY_NAMES,
                    agent_pos=trajectory[-1] if route_kind == "executed" else inst.start,
                    trajectory=trajectory, route_kind=route_kind,
                    rival_pos=rival_pos, rival_trajectory=rival_trajectory,
                    delivered_mask=route.delivered_mask if route is not None else 0,
                    autoplay_from=0 if autoplay else None, delay_ms=110,
                    large_avatars=True,
                )

        def on_dispatcher_route(route):
            st.session_state["llm_route"] = route
            st.session_state["llm_route_revision"] = st.session_state.get("llm_route_revision", 0) + 1
            show_dispatcher_city(route, autoplay=True)

        def reset_dispatcher_result():
            st.session_state.pop("llm_result", None)
            st.session_state.pop("llm_route", None)
            st.session_state["llm_route_revision"] = st.session_state.get("llm_route_revision", 0) + 1

        with l_col1:
            req_text = st.text_area(
                "Dispatcher Request",
                value=f"Plan an optimal route to complete all {len(inst.delivery_stops)} deliveries using A* with our own heuristic.",
                height=100,
            )
            llm_mode = st.selectbox("Dispatcher mode", ["mock", "live"],
                                    format_func={"mock": "Mock (sample request)", "live": "Live AI"}.get)
            if llm_mode == "mock":
                st.caption("Mock mode runs a scripted A* request on the current map.")
            use_val = st.checkbox("Check AI tool requests before running them", value=True)
            enable_rival = st.checkbox(
                f"Add {rival_name} rival", key="llm_enable_rival", on_change=reset_dispatcher_result,
                help="The assigned rival moves during route execution and can intercept the courier.",
            )
            dispatch_clicked = st.button("Dispatch Request", type="primary")
            if dispatch_clicked:
                reset_dispatcher_result()
            show_dispatcher_city(st.session_state.get("llm_route"))
            if dispatch_clicked:
                try:
                    with st.spinner("Dispatching request…", show_time=True):
                        st.session_state["llm_result"] = run_ui_dispatcher(
                            inst,
                            request_text=req_text,
                            llm_mode=llm_mode,
                            use_validation=use_val,
                            on_route=on_dispatcher_route,
                            enable_rival=enable_rival,
                        )
                except Exception as exc:
                    st.error(f"Dispatcher error: {exc}")
            route = st.session_state.get("llm_route")
            if route is not None and route.rival_trajectory:
                st.metric("Rival Simulation", {
                    "CAPTURED": "Courier captured",
                    "SUCCESS": "Route completed",
                    "INCOMPLETE": "Route ended early",
                }[route.outcome])
            l_res = st.session_state.get("llm_result")
            if l_res:
                st.metric("Dispatcher Status", l_res["status"])
                st.caption(
                    f"Tool Calls: {l_res['tool_calls_count']} | "
                    f"Validation Interventions: {l_res['validation_interventions']} | "
                    f"Latency: {l_res['total_latency_seconds']:.2f}s"
                )
                st.write("**Final Answer:**", l_res["final_answer"])
                with st.expander("Sense–Reason–Action Trace"):
                    st.json(l_res["steps"], expanded=1)

    with tab_tower:
        control_tower(st, inst, DISPLAY_NAMES, city_hash, city_view)

    ui_footer(st, text=DISPLAY_NAMES)


if __name__ == "__main__":
    main()
