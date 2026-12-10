"""RescueNet AI — Disaster-Relief Supply Coordination Dashboard (Streamlit MVP)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import folium
import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv
from streamlit_folium import st_folium

from agents.orchestrator import OrchestratorAgent
from agents.weather import create_custom_incident, create_incident_from_preset
from data.demo_network import DEMO_DISASTER_PRESETS, DEMO_NODES, DEMO_ROAD_EDGES, SUPPLY_CATALOG
from database.db import (
    approve_or_reject_delivery,
    fetch_all,
    fetch_one,
    init_db,
    update_delivery_status,
)
from database.models import VALID_DELIVERY_TRANSITIONS
from database.seed import seed_demo_data


load_dotenv()

DB_PATH = Path(os.getenv("RESCUENET_DB_PATH", "rescuenet.db"))

st.set_page_config(
    page_title="RescueNet AI — Relief Logistics Coordinator",
    page_icon="🚨",
    layout="wide",
)


def ensure_initialized() -> None:
    """Ensure SQLite schema and initial demo seed data exist."""
    init_db(DB_PATH)
    seed_demo_data(DB_PATH, force_reset=False)


def render_map(
    incident: dict,
    locations: list[dict],
    warehouses: list[dict],
    vehicles: list[dict],
    orders: list[dict],
) -> None:
    """Render Folium map of simulated road network, incidents, warehouses, vehicles, and routes."""
    center_lat = float(incident["latitude"])
    center_lon = float(incident["longitude"])
    fmap = folium.Map(location=[center_lat, center_lon], zoom_start=11, control_scale=True)

    # Simulated road edges
    edge_colors = {
        "OPEN": "#2e7d32",
        "FLOODED": "#ef6c00",
        "BLOCKED": "#c62828",
        "UNKNOWN": "#6a1b9a",
    }
    for edge in DEMO_ROAD_EDGES:
        u = DEMO_NODES[edge["u"]]
        v = DEMO_NODES[edge["v"]]
        color = edge_colors.get(edge["road_status"], "#546e7a")
        folium.PolyLine(
            locations=[[u["lat"], u["lon"]], [v["lat"], v["lon"]]],
            color=color,
            weight=3,
            opacity=0.55,
            tooltip=(
                f"SIMULATED ROAD: {u['name']} <-> {v['name']} | "
                f"Status={edge['road_status']} | Risk={edge['risk_level']} | {edge['hazard_note']}"
            ),
        ).add_to(fmap)

    # Proposed primary & alternative routes
    for order in orders:
        raw_route = order.get("proposed_route_json")
        if not raw_route:
            continue
        try:
            rplan = json.loads(raw_route)
        except json.JSONDecodeError:
            continue
        primary = rplan.get("primary_route")
        if primary and primary.get("coordinates"):
            folium.PolyLine(
                locations=primary["coordinates"],
                color="#0277bd",
                weight=6,
                opacity=0.9,
                tooltip=(
                    f"SUGGESTED PRIMARY ROUTE ({order['id']}): "
                    f"{' -> '.join(primary['node_names'])} | "
                    f"{primary['distance_km']} km | Risk={primary['overall_risk']}"
                ),
            ).add_to(fmap)
        for alt in rplan.get("alternatives", []):
            if alt.get("coordinates"):
                folium.PolyLine(
                    locations=alt["coordinates"],
                    color="#00838f",
                    weight=3,
                    dash_array="6 6",
                    opacity=0.8,
                    tooltip=(
                        f"ALTERNATIVE ({order['id']} - {alt.get('mode', 'alt')}): "
                        f"{' -> '.join(alt['node_names'])} | Risk={alt['overall_risk']}"
                    ),
                ).add_to(fmap)

    # Disaster epicenter
    folium.CircleMarker(
        location=[center_lat, center_lon],
        radius=16,
        color="#b71c1c",
        fill=True,
        fill_opacity=0.25,
        popup=f"INCIDENT ({incident['data_source']}): {incident['name']} | Risk={incident['risk_level']}",
    ).add_to(fmap)

    # Affected locations
    for loc in locations:
        folium.Marker(
            location=[float(loc["latitude"]), float(loc["longitude"])],
            popup=(
                f"<b>{loc['name']}</b> ({loc['data_source']})<br>"
                f"Pop: {loc['affected_population']} | Urgency: {loc['urgency_score']}/5<br>"
                f"Needs: {loc['needs_json']}"
            ),
            tooltip=f"Affected: {loc['name']} (Urgency {loc['urgency_score']}/5)",
            icon=folium.Icon(color="red", icon="exclamation-sign"),
        ).add_to(fmap)

    # Warehouses
    for wh in warehouses:
        folium.Marker(
            location=[float(wh["latitude"]), float(wh["longitude"])],
            popup=f"<b>Warehouse {wh['id']}</b>: {wh['name']} ({wh['data_source']})",
            tooltip=f"Warehouse: {wh['name']}",
            icon=folium.Icon(color="blue", icon="home"),
        ).add_to(fmap)

    # Vehicles
    for veh in vehicles:
        vcolor = "green" if veh["status"] == "AVAILABLE" else "orange"
        folium.Marker(
            location=[float(veh["latitude"]) + 0.002, float(veh["longitude"]) + 0.002],
            popup=(
                f"<b>{veh['id']} - {veh['name']}</b> ({veh['data_source']})<br>"
                f"Type: {veh['vehicle_type']} | Cap: {veh['capacity_kg']} kg | Status: {veh['status']}"
            ),
            tooltip=f"Vehicle {veh['id']}: {veh['status']} ({veh['capacity_kg']} kg)",
            icon=folium.Icon(color=vcolor, icon="road"),
        ).add_to(fmap)

    st_folium(fmap, width=None, height=440, returned_objects=[])


def main() -> None:
    ensure_initialized()

    # Header & Safety Banner
    st.title("🚨 RescueNet AI — Emergency Relief Supply Coordinator")
    st.warning(
        "**DEMO / SIMULATED DECISION-SUPPORT PROTOTYPE** — Not an autonomous dispatch authority. "
        "All coordinates, weather summaries, vehicle positions, and road statuses are SIMULATED or USER-ENTERED "
        "unless an optional live feed is explicitly configured. Suggested routes require authoritative local confirmation, "
        "and every dispatch requires explicit human approval."
    )

    incidents = fetch_all(DB_PATH, "SELECT * FROM incidents ORDER BY created_at DESC, id DESC")
    if not incidents:
        st.error("No incidents found in database. Use 'Reset Demo Database' in the sidebar.")
        return

    # Sidebar Controls
    with st.sidebar:
        st.header("Incident & Agent Controls")
        inc_options = {f"{i['id']} — {i['name']} [{i['data_source']}]": i["id"] for i in incidents}
        selected_label = st.selectbox("Active Incident", list(inc_options.keys()))
        selected_inc_id = inc_options[selected_label]

        if st.button("🤖 Run Multi-Agent Coordination", type="primary", width="stretch"):
            orchestrator = OrchestratorAgent(DB_PATH)
            state, results = orchestrator.run_coordination(selected_inc_id)
            if state.errors:
                st.error(f"Coordination completed with errors: {'; '.join(state.errors)}")
            else:
                st.success(f"Coordinated {len(state.orders)} orders for {selected_inc_id}. Review approvals tab.")
            st.session_state["last_results"] = [
                {"agent": r.agent_name, "summary": r.summary, "warnings": r.warnings}
                for r in results
            ]
            st.rerun()

        st.divider()
        st.subheader("Trigger Demo Disaster")
        preset_choice = st.selectbox("Demo Scenario Preset", list(DEMO_DISASTER_PRESETS.keys()))
        if st.button("⚡ Create & Coordinate Demo Incident", width="stretch"):
            new_inc_id, msg = create_incident_from_preset(DB_PATH, preset_choice)
            OrchestratorAgent(DB_PATH).run_coordination(new_inc_id)
            st.success(f"{msg} Multi-agent plan generated.")
            st.rerun()

        with st.expander("➕ Create Custom Incident (User-Entered)"):
            with st.form("custom_incident_form"):
                c_name = st.text_input("Incident Name", value="Local Flood Relief Request")
                c_type = st.selectbox("Disaster Type", ["Flood", "Cyclone", "Earthquake", "Landslide"])
                c_sev = st.slider("Severity (1-5)", 1, 5, 4)
                c_weather = st.text_input("Weather Observation", value="Heavy rain reported locally")
                shelter_nodes = [
                    k for k, v in DEMO_NODES.items() if v["type"] == "shelter"
                ]
                c_node = st.selectbox(
                    "Affected Location Node",
                    shelter_nodes,
                    format_func=lambda k: f"{k} ({DEMO_NODES[k]['name']})",
                )
                c_pop = st.number_input("Affected Population", min_value=1, value=600, step=50)
                c_urg = st.slider("Location Urgency (1-5)", 1, 5, 4)
                c_water = st.number_input("Water (L)", min_value=1, value=400, step=50)
                c_food = st.number_input("Food Packs", min_value=1, value=150, step=25)
                c_med = st.number_input("Medicine Kits", min_value=1, value=40, step=10)
                c_kit = st.number_input("Emergency Kits", min_value=1, value=60, step=10)
                submitted = st.form_submit_button("Create & Coordinate")
                if submitted:
                    try:
                        new_id, msg = create_custom_incident(
                            db_path=DB_PATH,
                            name=c_name,
                            disaster_type=c_type,
                            severity=int(c_sev),
                            weather_summary=c_weather,
                            road_node_id=c_node,
                            affected_population=int(c_pop),
                            urgency_score=int(c_urg),
                            needs={
                                "Water (L)": int(c_water),
                                "Food Packs": int(c_food),
                                "Medicine Kits": int(c_med),
                                "Emergency Kits": int(c_kit),
                            },
                        )
                        OrchestratorAgent(DB_PATH).run_coordination(new_id)
                        st.success(msg)
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

        st.divider()
        if st.button("🔄 Reset Demo Database", width="stretch"):
            seed_demo_data(DB_PATH, force_reset=True)
            st.success("Demo database reset to initial seeded state.")
            st.rerun()

    # Load data for dashboard
    incident = fetch_one(DB_PATH, "SELECT * FROM incidents WHERE id = ?", (selected_inc_id,))
    locations = fetch_all(DB_PATH, "SELECT * FROM locations WHERE incident_id = ?", (selected_inc_id,))
    warehouses = fetch_all(DB_PATH, "SELECT * FROM warehouses ORDER BY id")
    inventory = fetch_all(
        DB_PATH,
        """
        SELECT i.*, w.name AS warehouse_name
        FROM inventory i JOIN warehouses w ON i.warehouse_id = w.id
        ORDER BY i.warehouse_id, i.item_name
        """,
    )
    orders = fetch_all(
        DB_PATH,
        """
        SELECT o.*, l.name AS location_name
        FROM orders o JOIN locations l ON o.location_id = l.id
        WHERE o.incident_id = ?
        ORDER BY o.priority_score DESC, o.urgency DESC
        """,
        (selected_inc_id,),
    )
    order_items = fetch_all(
        DB_PATH,
        """
        SELECT oi.*
        FROM order_items oi JOIN orders o ON oi.order_id = o.id
        WHERE o.incident_id = ?
        ORDER BY oi.order_id, oi.item_name
        """,
        (selected_inc_id,),
    )
    vehicles = fetch_all(DB_PATH, "SELECT * FROM vehicles ORDER BY id")
    deliveries = fetch_all(
        DB_PATH,
        """
        SELECT d.*, o.priority_tier, o.priority_score, o.safety_status, o.safety_notes,
               o.shortage_flag, l.name AS location_name, v.name AS vehicle_name, v.capacity_kg
        FROM deliveries d
        JOIN orders o ON d.order_id = o.id
        JOIN locations l ON d.location_id = l.id
        JOIN vehicles v ON d.vehicle_id = v.id
        WHERE o.incident_id = ?
        ORDER BY o.priority_score DESC, d.created_at DESC
        """,
        (selected_inc_id,),
    )
    audit_events = fetch_all(
        DB_PATH,
        """
        SELECT * FROM audit_events
        WHERE incident_id = ? OR incident_id IS NULL
        ORDER BY id DESC LIMIT 100
        """,
        (selected_inc_id,),
    )

    # Top KPI Metrics
    active_inc_cnt = len([i for i in incidents if i["status"] == "ACTIVE"])
    pending_ord_cnt = len(
        [o for o in orders if o["status"] not in ("DELIVERED", "CANCELLED", "REJECTED")]
    )
    avail_veh_cnt = len([v for v in vehicles if v["status"] == "AVAILABLE"])
    completed_del_cnt = len(
        fetch_all(DB_PATH, "SELECT id FROM deliveries WHERE delivery_status = 'DELIVERED'")
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Active Incidents", active_inc_cnt)
    m2.metric("Pending Orders (Selected)", pending_ord_cnt)
    m3.metric("Available Vehicles", f"{avail_veh_cnt} / {len(vehicles)}")
    m4.metric("Completed Deliveries (All)", completed_del_cnt)

    # Tabs
    tab_overview, tab_supply, tab_dispatch, tab_logs = st.tabs(
        [
            "🗺️ Overview & Risk Map",
            "📦 Inventory, Orders & Fleet",
            "✅ Human Approval & Dispatch",
            "🧠 Agent Decision Log",
        ]
    )

    with tab_overview:
        c_left, c_right = st.columns([1.1, 1.9])
        with c_left:
            st.subheader("Incident Summary")
            risk = incident["risk_level"]
            risk_badge = {
                "LOW": "🟢 LOW",
                "MEDIUM": "🟡 MEDIUM",
                "HIGH": "🟠 HIGH",
                "CRITICAL": "🔴 CRITICAL",
                "UNKNOWN": "🟣 UNKNOWN",
            }.get(risk, risk)
            st.markdown(
                f"""
                - **ID:** `{incident['id']}`
                - **Name:** {incident['name']}
                - **Type / Severity:** {incident['disaster_type']} ({incident['severity']}/5)
                - **Estimated Risk:** {risk_badge}
                - **Data Source:** `{incident['data_source']}` *(Not live telemetry)*
                - **Weather:** {incident['weather_summary']}
                """
            )
            st.subheader("Affected Locations & Needs")
            loc_rows = []
            for loc in locations:
                needs = json.loads(loc["needs_json"])
                needs_str = ", ".join(f"{k}: {v}" for k, v in needs.items())
                loc_rows.append(
                    {
                        "Location": loc["name"],
                        "Pop.": loc["affected_population"],
                        "Urgency": f"{loc['urgency_score']}/5",
                        "Source": loc["data_source"],
                        "Requested Supplies": needs_str,
                    }
                )
            st.dataframe(pd.DataFrame(loc_rows), width="stretch", hide_index=True)

            if not orders:
                st.info("Click **Run Multi-Agent Coordination** in the sidebar to generate prioritized orders, routes, and vehicle assignments.")

        with c_right:
            st.subheader("Simulated Network & Proposed Routes Map")
            st.caption(
                "Legend — Roads: Green=OPEN, Orange=FLOODED, Red=BLOCKED, Purple=UNKNOWN | "
                "Routes: Solid Blue=Primary Suggested, Dashed Teal=Alternative"
            )
            try:
                render_map(incident, locations, warehouses, vehicles, orders)
            except Exception as exc:
                st.warning(f"Map renderer fallback active ({exc}). Coordinates remain available in tables.")

    with tab_supply:
        st.subheader("Prioritized Relief Orders")
        if orders:
            ord_df = pd.DataFrame(
                [
                    {
                        "Order ID": o["id"],
                        "Location": o["location_name"],
                        "Priority Tier": o["priority_tier"],
                        "Score": o["priority_score"],
                        "Weight (kg)": o["total_weight_kg"],
                        "Warehouse": o["assigned_warehouse_id"] or "Unassigned",
                        "Vehicle": o["assigned_vehicle_id"] or "Unassigned",
                        "Shortage?": "YES" if o["shortage_flag"] else "No",
                        "Safety": o["safety_status"],
                        "Status": o["status"],
                        "Safety / Route Notes": o["safety_notes"],
                    }
                    for o in orders
                ]
            )
            st.dataframe(ord_df, width="stretch", hide_index=True)

            st.markdown("**Order Item Allocations & Shortages**")
            items_df = pd.DataFrame(order_items)[
                ["order_id", "item_name", "requested_qty", "allocated_qty", "shortage_qty", "unit_weight_kg"]
            ]
            st.dataframe(items_df, width="stretch", hide_index=True)
        else:
            st.info("No orders generated yet for this incident. Run Multi-Agent Coordination.")

        col_inv, col_veh = st.columns(2)
        with col_inv:
            st.subheader("Warehouse Stock & Low-Stock Alerts (SIMULATED)")
            inv_df = pd.DataFrame(inventory)
            inv_df["Low Stock?"] = inv_df["quantity"] <= inv_df["reorder_threshold"]
            st.dataframe(
                inv_df[
                    ["warehouse_id", "warehouse_name", "item_name", "quantity", "reorder_threshold", "Low Stock?"]
                ],
                width="stretch",
                hide_index=True,
            )
            fig = px.bar(
                inv_df,
                x="item_name",
                y="quantity",
                color="warehouse_id",
                barmode="group",
                title="Current Warehouse Stock by Supply Item",
            )
            st.plotly_chart(fig, width="stretch")

        with col_veh:
            st.subheader("Fleet Availability & Capacity (SIMULATED)")
            veh_df = pd.DataFrame(vehicles)[
                ["id", "name", "vehicle_type", "warehouse_id", "current_location_name", "capacity_kg", "status", "data_source"]
            ]
            st.dataframe(veh_df, width="stretch", hide_index=True)

    with tab_dispatch:
        st.subheader("Human-in-the-Loop Dispatch Approval Gate")
        st.caption(
            "Safety Agent validates stock, vehicle capacity, and route hazards. "
            "Human operator must explicitly approve before a delivery can be dispatched."
        )

        if not deliveries:
            st.info("No planned deliveries yet for this incident. Run Multi-Agent Coordination first.")
        else:
            for d in deliveries:
                with st.container(border=True):
                    c1, c2, c3 = st.columns([2.2, 1.5, 1.5])
                    route_warnings = json.loads(d["route_warnings_json"] or "[]")
                    with c1:
                        st.markdown(
                            f"**{d['id']}** (Order `{d['order_id']}` -> **{d['location_name']}**) | "
                            f"Priority: **{d['priority_tier']}** ({d['priority_score']})"
                        )
                        st.write(f"Route ({d['warehouse_id']}): {d['route_summary']}")
                        st.write(
                            f"Vehicle: `{d['vehicle_id']}` ({d['vehicle_name']}, {d['capacity_kg']} kg) | "
                            f"Route Risk: **{d['route_risk_level']}** | Safety: **{d['safety_status']}**"
                        )
                        if d["safety_notes"]:
                            st.caption(f"Safety/Validation Notes: {d['safety_notes']}")
                        for rw in route_warnings:
                            st.warning(f"Route Flag: {rw}")

                    with c2:
                        st.markdown(f"**Approval:** `{d['approval_status']}`")
                        if d["approval_status"] == "PENDING_HUMAN_APPROVAL":
                            op_name = st.text_input(
                                "Operator Name", value="Duty Coordinator", key=f"op_{d['id']}"
                            )
                            op_note = st.text_input(
                                "Approval Note", value="", key=f"note_{d['id']}"
                            )
                            ack = False
                            if d["safety_status"] == "WARNING":
                                ack = st.checkbox(
                                    "Confirm local route/stock advisories reviewed",
                                    key=f"ack_{d['id']}",
                                )
                            b_app, b_rej = st.columns(2)
                            with b_app:
                                if st.button(
                                    "✅ Approve",
                                    key=f"approve_{d['id']}",
                                    disabled=(d["safety_status"] == "BLOCKED"),
                                    width="stretch",
                                ):
                                    ok, msg = approve_or_reject_delivery(
                                        DB_PATH,
                                        d["id"],
                                        "APPROVED",
                                        operator_name=op_name,
                                        notes=op_note,
                                        acknowledge_warnings=ack,
                                    )
                                    if ok:
                                        st.success(msg)
                                        st.rerun()
                                    else:
                                        st.error(msg)
                            with b_rej:
                                if st.button("❌ Reject", key=f"reject_{d['id']}", width="stretch"):
                                    ok, msg = approve_or_reject_delivery(
                                        DB_PATH,
                                        d["id"],
                                        "REJECTED",
                                        operator_name=op_name,
                                        notes=op_note,
                                    )
                                    if ok:
                                        st.warning(msg)
                                        st.rerun()
                                    else:
                                        st.error(msg)
                        else:
                            st.caption(f"By: {d['approved_by'] or 'N/A'} | Note: {d['approval_notes'] or '-'}")

                    with c3:
                        st.markdown(f"**Delivery Status:** `{d['delivery_status']}`")
                        next_options = list(VALID_DELIVERY_TRANSITIONS.get(d["delivery_status"], ()))
                        if d["approval_status"] != "APPROVED" and "DISPATCHED" in next_options:
                            next_options.remove("DISPATCHED")

                        if next_options:
                            chosen_status = st.selectbox(
                                "Update Status",
                                next_options,
                                key=f"status_sel_{d['id']}",
                            )
                            if st.button("🚚 Apply Status", key=f"status_btn_{d['id']}", width="stretch"):
                                ok, msg = update_delivery_status(DB_PATH, d["id"], chosen_status)
                                if ok:
                                    st.success(msg)
                                    st.rerun()
                                else:
                                    st.error(msg)
                        else:
                            st.caption("Terminal status or awaiting human approval.")

    with tab_logs:
        st.subheader("Agent Activity & Decision Audit Log")
        if audit_events:
            agent_filter = st.multiselect(
                "Filter by Agent",
                sorted({e["agent_name"] for e in audit_events}),
                default=[],
            )
            filtered = [
                e for e in audit_events if not agent_filter or e["agent_name"] in agent_filter
            ]
            log_df = pd.DataFrame(filtered)[
                ["timestamp", "incident_id", "agent_name", "event_type", "summary", "details_json"]
            ]
            st.dataframe(log_df, width="stretch", hide_index=True)
        else:
            st.info("No audit events recorded yet.")


if __name__ == "__main__":
    main()
    def create_app():
    app = Flask(__name__)
    return app
    app = create_app()
    app = my_app
    python -c "import app; print(app.app)"
