"""Streamlit dashboard for running and inspecting the semester project."""

from dataclasses import replace

import matplotlib.pyplot as plt
import pandas as pd

from delivery.control.day import simulate_day
from delivery.control.dispatcher import dispatch
from delivery.control.risk import DeliveryRisk
from delivery.control.routing import Router
from delivery.control.settings import load_settings
from delivery.llm.client import OpenAICompatibleClient, sanitize_secrets
from delivery.ui.backend import render_map_figure


def control_tower(st, instance, display_names, slip_probability):
    st.caption(display_names)
    st.subheader("Smart City Delivery Control Tower")
    settings = load_settings(instance)
    st.caption(f"{settings.source} · {settings.fleet_size} vehicles · {settings.parcels_per_day} daily parcels")
    st.caption(f"City {instance.id} · CMS seed IDs {', '.join(instance.cms_ids)}")
    day = int(st.number_input("Simulated day", min_value=0, max_value=999, value=0, key="tower_day_seed"))
    configuration = st.selectbox("Configuration", ("C2", "C1", "C0"), key="tower_configuration",
                                 format_func={"C0": "C0 · FIFO and nominal route", "C1": "C1 · CSP and nominal route",
                                              "C2": "C2 · CSP and risk-aware route"}.get)
    disruption = st.selectbox("Disruption", (None, "all", *settings.disruption_events), key="tower_disruption",
                              format_func=lambda event: "Normal day" if event is None else
                              "All assigned disruptions" if event == "all" else event.replace("_", " ").title())
    run_clicked = st.button("Run fleet day", type="primary", key="tower_run")
    with st.expander("Control Tower dispatcher"):
        request = st.text_input("Request", value="Is the east corridor risky now?", key="tower_request")
        mode = st.radio("Dispatcher mode", ("Offline", "Live model"), horizontal=True, key="tower_llm_mode")
        dispatch_clicked = st.button("Dispatch", key="tower_dispatch")
    if run_clicked or dispatch_clicked:
        context_key = (instance.id, slip_probability)
        if st.session_state.get("tower_context_key") != context_key:
            configured = replace(instance, slip_probability=slip_probability)
            with st.spinner("Preparing the city and risk network..."):
                router = Router(configured)
                st.session_state["tower_context"] = (router, DeliveryRisk(settings, instance.seed, router))
                st.session_state["tower_context_key"] = context_key
        router, risk = st.session_state["tower_context"]
        if run_clicked:
            with st.spinner("Scheduling and running the fleet..."):
                st.session_state["tower_result"] = simulate_day(router, settings, risk, day, configuration, disruption)
        if dispatch_clicked:
            try:
                client = OpenAICompatibleClient() if mode == "Live model" else None
                st.session_state["tower_answer"] = dispatch(request, router, risk, client=client)
            except Exception as exc:
                st.session_state["tower_answer"] = {"status": "ERROR", "error": sanitize_secrets(str(exc))}

    if answer := st.session_state.get("tower_answer"):
        if answer.get("answer"):
            st.write(answer["answer"])
        elif answer.get("error"):
            st.warning(answer["error"])
        with st.expander("Dispatcher result", expanded=True):
            st.json({key: value for key, value in answer.items() if key != "stamp"})
    if not (result := st.session_state.get("tower_result")):
        overview = render_map_figure(instance, agent_pos=instance.start, stamp_text=display_names)
        st.pyplot(overview)
        plt.close(overview)
        return
    metrics = st.columns(4)
    metrics[0].metric("On time", f"{result['on_time_rate']:.0%}")
    metrics[1].metric("Travel cost", f"{result['cost']:.0f}")
    metrics[2].metric("Interceptions", result["interceptions"])
    metrics[3].metric("Undispatched", result["undispatched"])
    st.caption(f"Day {result['day']} · {result['configuration']} · {result['disruption'] or 'normal day'}")
    left, right = st.columns(2)
    with left:
        st.subheader("Initial schedule")
        st.dataframe(pd.DataFrame(
            [{"Parcel": pid, "Vehicle": trip[0], "Slot": trip[1], "Reload wave": trip[2]}
             for pid, trip in result["initial_schedule"].items()]
        ), hide_index=True)
        st.subheader("Disruptions and rescheduling")
        st.dataframe(pd.DataFrame(
            [{key: value for key, value in change.items() if key not in {"assignments", "closed_edge"}}
             for change in result["changes"]]
        ), hide_index=True)
        for change in result["changes"]:
            if "assignments" in change:
                with st.expander(f"Revised schedule at slot {change['slot']}"):
                    st.dataframe(pd.DataFrame(
                        [{"Parcel": pid, "Vehicle": trip[0], "Slot": trip[1], "Reload wave": trip[2]}
                         for pid, trip in change["assignments"].items()]
                    ), hide_index=True)
    with right:
        st.subheader("Trip replay and rival")
        if result["trips"]:
            trip_id = st.selectbox("Trip", range(len(result["trips"])), key="tower_trip",
                                   format_func=lambda index: f"Vehicle {result['trips'][index]['vehicle']} · "
                                   f"slot {result['trips'][index]['slot']} · wave {result['trips'][index]['wave']}")
            trip = result["trips"][trip_id]
            frame = len(trip["route"]) - 1
            if frame:
                frame = st.slider("Replay step", 0, frame, frame, key=f"tower_frame_{trip_id}_{frame}")
            figure = render_map_figure(instance, agent_pos=trip["route"][frame], rival_pos=trip["rival"][frame],
                                       trajectory=trip["route"][:frame + 1], stamp_text=display_names)
            st.pyplot(figure)
            plt.close(figure)
            st.caption(f"{trip['status']} · {trip['slips']} slips · {trip['replans']} replans")
    st.subheader("Parcel outcomes and delay risks")
    st.dataframe(pd.DataFrame(result["deliveries"]), hide_index=True)
