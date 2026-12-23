"""Assemble the reproducible eight-page semester-project report."""

from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

from delivery.experiments.oel_report import (
    BODY_WIDTH, COLUMN, HEIGHT, MARGIN, RIGHT, WIDTH, block, figure, heading, paragraph, table,
)
from delivery.stamp import STAMP


def ci(values, scale=1, decimals=2):
    mean, lo, hi = (value * scale for value in values)
    return f"{mean:.{decimals}f} [{lo:.{decimals}f}, {hi:.{decimals}f}]"


def build_project_report(data, output):
    canvas = Canvas(str(output / "report.pdf"), pagesize=letter, invariant=True)
    canvas.setTitle("Smart City Delivery Control Tower")
    canvas.setAuthor(STAMP)
    top = HEIGHT - MARGIN
    settings, city = data["settings"], data["instance"]
    rival, risk = data["rival"], data["risk"]
    disruptions = ", ".join(
        f"{event['type']} at slot {event['slot']} (target {event['target']})"
        for event in settings["disruptions"]
    )

    def page():
        canvas.setFont("Times-Roman", 8)
        canvas.drawString(MARGIN, 30, "CS-370 Semester Project" + (" — preview" if data["quick"] else ""))
        canvas.drawCentredString(WIDTH / 2, 18, STAMP)
        canvas.drawRightString(WIDTH - MARGIN, 30, str(canvas.getPageNumber()))
        canvas.showPage()

    def columns(y, left, right):
        block(canvas, MARGIN, y, COLUMN, *left)
        block(canvas, RIGHT, y, COLUMN, *right)

    canvas.setFont("Times-Roman", 23)
    canvas.drawCentredString(WIDTH / 2, top, "Smart City Delivery Control Tower")
    canvas.setFont("Times-Roman", 10)
    canvas.drawCentredString(WIDTH / 2, top - 23, STAMP)
    canvas.drawCentredString(WIDTH / 2, top - 38, "CS-370 Artificial Intelligence — Semester Project")
    y = block(canvas, MARGIN, top - 58, BODY_WIDTH, paragraph(
        f"<b>Abstract—</b> We extend the OEL city into a fleet control tower with adversarial search, constrained "
        f"parcel scheduling, a learned delivery-risk network, and a validated natural-language interface. "
        f"The system reuses the OEL A* implementation and evaluates three configurations on {len(data['days']) // 3} "
        "paired simulated days. The same seed and disruption settings are used for the three configurations."
    ), paragraph("<b>Index Terms—</b> Adversarial search, Bayesian networks, CSP, fleet scheduling, delivery risk."))
    columns(y, [
        heading("I. SYSTEM AND INSTANCE"),
        paragraph(f"The assigned city is {city['instance_id']} on a {city['grid_size']} × {city['grid_size']} grid. Its rival is "
                  f"{escape(city['adversary'])}, with search depth {city['adversary_search_depth']} and "
                  f"vehicle slip probability {city['slip_probability']:.2f}. The project extension was loaded from "
                  f"{escape(settings['source'])}. The depot is {city['start']} and the base delivery stops are "
                  f"{city['delivery_stops']}."),
        paragraph(f"The fleet has {settings['fleet_size']} vehicles of capacity {settings['vehicle_capacity']}. "
                  f"The horizon is {settings['time_slots']} slots and {settings['charging_bays']} charging bays "
                  f"can be reserved per slot. Daily demand is {settings['parcels_per_day']} parcels and stress demand "
                  f"is {settings['stress_parcels']}. The demand generator uses dated requests at the CMS city stops."),
        paragraph(f"<b>Disruptions.</b> {escape(disruptions)}. "
                  "A depot outage reduces available bays, a rush request adds demand, and a rival swarm grants extra rival moves "
                  "per courier step. The day scheduler reruns over pending jobs."),
    ], [
        heading("II. PEAS AND ARCHITECTURE"),
        paragraph("<b>Performance.</b> Maximize on-time handoffs and minimize route cost and interceptions, subject "
                  "to slot limits, class restrictions and depot capacity."),
        paragraph("<b>Environment.</b> A fully observable, sequential, discrete multi-agent city with weighted terrain. "
                  "Movement can slip. Dispatch demand and disruption status change during the day."),
        paragraph("<b>Actuators.</b> Assign or hold parcels, issue a route, move one cardinal step, wait, "
                  "or recompute the remaining assignments."),
        paragraph("<b>Sensors.</b> Vehicle positions and realized moves, parcel state, observed disruptions, "
                  "congestion evidence and rival location within the tactical window."),
        paragraph("<b>OEL reuse.</b> A common Router exposes plan(start, goals) and cost(a, b). It uses the OEL grid, "
                  "street masks, admissible spanning-tree heuristic and A*. Risk adds a nonnegative entry surcharge "
                  "so the original relaxed bound remains admissible. Cost lookups used by the CSP are cached."),
    ])
    if (output / "figures" / "day_route.png").exists():
        block(canvas, (WIDTH - 255) / 2, 340, 255,
              *figure(output, "day_route", "Fig. 1. Example executed trip and rival position.", width=255))
    page()

    y = block(canvas, MARGIN, top, BODY_WIDTH, heading("III. TASK 1 — RIVAL AGENT"),
              *table("I", "Nodes expanded and leaf evaluations in the same local game position",
                     ("Depth", "Minimax nodes", "Alpha-Beta nodes", "Minimax leaves", "Alpha-Beta leaves"),
                     [(r["depth"], r["minimax_nodes"], r["alpha_beta_nodes"], r["minimax_leaves"],
                       r["alpha_beta_leaves"]) for r in rival["pruning"]], (64, 113, 115, 115, 117)),
              *table("II", f"Outcomes over {len(rival['games'])} seeded games, Wilson 95% CI",
                     ("Outcome", "Count", "Rate % [95% CI]"),
                     [(r["outcome"], r["count"], ci(r["rate_ci"], 100, 1)) for r in rival["game_summary"]],
                     (154, 132, 238)))
    columns(y, [
        paragraph("The tactical game alternates courier and rival moves in a bounded grid window. Minimax expands "
                  "every child. Alpha-Beta keeps lower and upper utility bounds and stops branches that cannot change "
                  "the selected value. The benchmark asserts equality at every reported depth."),
        paragraph("Outside the window both actors follow a nominal route toward their objectives. The chaser "
                  "targets the courier, the blocker targets a stop, and the interceptor targets a midpoint. "
                  "In the local game the assigned search depth controls lookahead."),
    ], [
        paragraph(f"The evaluator scores deliveries, remaining work, rival distance and escape mobility. It also "
                  f"supports a cost-margin feature for games with an explicit cost budget. We selected "
                  f"<b>{rival['selected']}</b> weights on separate seeds, "
                  f"ranking candidates by wins, losses, delivered count and cost. Weights: "
                  f"{escape(str(list(rival['weights'].values())))}."),
        paragraph(f"The evaluation uses the canonical depot and nearby stops {rival['goals']}, with a 65-step cap. "
                  f"Mean replans per game with 95% CI: {ci(rival['replans'])}. A slip or a tactical departure "
                  "from the planned path triggers replanning from the realized position."),
    ])
    page()

    constraints = (
        ("Delivery window", "Only trips with an assigned slot inside the parcel window enter its domain."),
        ("Special class", "The assigned vehicle must list the class in its instructor-provided capability list."),
        ("Capacity", "Total package units cannot exceed vehicle capacity between successive depot reloads."),
        ("Travel and sequence", "Each trip has an ordered stop template with an A* cost check for outbound, inter-stop and return travel."),
        ("Charging bays", "A slot reserves at most the available number of vehicles. Each vehicle's reload waves are serial."),
        ("Wind drift", "Trips reserve recovery time based on exposed moves. Tunnel links enter the OEL cost check."),
    )
    y = block(canvas, MARGIN, top, BODY_WIDTH, heading("IV. TASK 2 — FLEET SCHEDULING"),
              *table("III", "CSP constraints", ("Constraint", "Enforcement"), constraints, (132, 392)),
              *table("IV", "Daily and stress scheduling runs", ("Instance", "Parcels", "Method", "Status", "Tried", "Time (s)"),
                     [(r["instance"], r["parcels"], r["method"], r["status"], r["tried"], f"{r['seconds']:.4f}")
                      for r in data["scheduling"]], (74, 68, 127, 81, 79, 95)))
    columns(y, [
        paragraph("Each variable is a parcel. Its domain is a vehicle, slot and reload wave. An assigned wave "
                  "follows a depot-based route template. We bound its travel and wind allowance with nominal cost "
                  f"budget {data['wave_budget']} and use {settings['waves_per_slot']} waves per reserved vehicle and slot."),
        paragraph("This model permits many parcels in one slot and reuses vehicle capacity after a depot reload. "
                  "Parcels sharing a destination may be unloaded at the same stop. The instructor provides the slot "
                  "count but does not specify the conversion between grid costs and clock time."),
    ], [
        paragraph("Backtracking selects minimum remaining values and forward-checks every remaining domain after "
                  "each load change. It can prove infeasibility when it exhausts the search and reports a limit "
                  "when the trial cap intervenes."),
        paragraph("Min-conflicts samples complete assignments, selects a parcel on an overloaded trip, and tests "
                  "alternative placements to reduce overload. It can be faster on large, flexible instances but "
                  "cannot prove infeasibility. Timings exclude shared map and domain construction."),
    ])
    page()

    y = block(canvas, MARGIN, top, BODY_WIDTH, heading("V. TASK 3 — BAYESIAN RISK MODEL"),
              *figure(output, "network", "Fig. 2. Six-node fitted Bayesian network.", width=BODY_WIDTH))
    columns(y, [
        paragraph(f"Weather, rush hour, {escape(settings['extra_risk_causes'][0])}, and "
                  f"{escape(settings['extra_risk_causes'][1])} are binary roots. Weather, rush hour and the first "
                  "assigned cause affect congestion. Congestion, weather and both assigned causes affect delay. "
                  "The root names refer to conditions, not to individual people."),
        paragraph(f"We simulated {risk['training_runs']:,} seeded traffic episodes on OEL routes from the assigned "
                  "depot to the delivery stops. For each episode we draw environmental conditions, congested traffic, "
                  "slip counts and waiting time. We record delay when the simulated travel cost exceeds the nominal "
                  "cost plus the deadline allowance. CPTs use observed counts with add-one smoothing."),
    ], [
        paragraph("Every CPT row reports P(node = 1 | parents). The probability of zero is its complement. "
                  "pgmpy variable elimination marginalizes variables missing from the query evidence."),
        paragraph("Rejection sampling draws variables in topological order and discards any draw that disagrees with "
                  "the evidence. The table of accepted samples makes the initialization cost and the effect of rare "
                  "evidence visible. Simulated data establish internal behavior only."),
    ])
    page()

    tables = risk["cpts"]
    y = block(canvas, MARGIN, top, BODY_WIDTH, heading("VI. ESTIMATED PROBABILITY TABLES"),
              *table("V", "Fitted probability of state 1 for every parent assignment",
                     ("Node", "Parent assignment", "P(state = 1)"),
                     [(r["node"], r["parents"] or "No parents", f"{r['p_true']:.5f}") for r in tables],
                     (113, 314, 97), padding=3))
    block(canvas, MARGIN, y, BODY_WIDTH, paragraph(
        "Rare parent combinations have fewer observations. Smoothing prevents deterministic probabilities from "
        "sparse simulated counts, but it does not compensate for omitted causes or errors in the simulator."
    ))
    page()

    query_rows = [(r["query"], r["draws"], r["accepted"], f"{r['exact']:.4f}",
                   "N/A" if r["estimated"] is None else f"{r['estimated']:.4f}",
                   "N/A" if r["absolute_error"] is None else f"{r['absolute_error']:.4f}") for r in risk["queries"]]
    y = block(canvas, MARGIN, top, BODY_WIDTH, heading("VII. INFERENCE AND RISK-AWARE ROUTING"),
              *table("VI", "Exact variable elimination compared with prior rejection sampling",
                     ("Query", "Draws", "Accepted", "Exact", "Estimate", "Abs. error"),
                     query_rows, (161, 72, 71, 73, 73, 74)))
    cols = [
        paragraph("The last two questions show explaining away: after observing congestion, observing rush hour "
                  "changes the posterior probability that rain was also a cause. The first two ask about delay."),
        paragraph(f"Approach costs use c × (1 + {settings['risk_factor']} × P(delay)). The nominal A* heuristic "
                  "remains a lower bound because the multiplier is at least one."),
    ]
    example = risk["route_example"]
    detail = ([paragraph(f"For {example['start']} to {example['goal']}, nominal A* costs {example['nominal']:.1f}. "
                         f"Under congestion pricing that route costs {example['nominal_risk']:.1f}; the revised "
                         f"route costs {example['adjusted']:.1f}. Fig. 3 uses the same start and destination.")]
              if example else [paragraph("The tested origin-destination pairs retained the same route under this risk evidence.")])
    columns(y, cols, detail)
    if example:
        width = BODY_WIDTH * .85
        block(canvas, (WIDTH - width) / 2, y - 110, width,
              *figure(output, "risk_routes", "Fig. 3. Nominal and risk-aware A* routes.", width=width))
    page()

    rows = [(r["configuration"], ci(r["on_time_rate"], 100, 1), ci(r["cost"]), ci(r["interceptions"]))
            for r in data["summary"]]
    y = block(canvas, MARGIN, top, BODY_WIDTH, heading("VIII. TASK 4 — INTEGRATED CONTROL TOWER"),
              *table("VII", "Configuration comparison, daily means and Student's t 95% CI",
                     ("Configuration", "On time %", "Realized cost", "Interceptions"), rows, (112, 137, 142, 133)),
              *table("VIII", f"Dispatcher test outcomes ({data['provider']})",
                     ("Request", "Expected tool", "Actual tool", "Status"),
                     [(r["request"], r["expected_tool"], r["actual_tool"] or "None", r["status"])
                      for r in data["dispatcher"]], (240, 98, 106, 80)))
    ordinary = [r for r in data["dispatcher"] if not r["fault_injection"]]
    live = data.get("live_dispatcher", [])
    columns(y, [
        paragraph("C0 dispatches FIFO with the nominal OEL cost and safety eligibility. C1 optimizes assignments "
                  "with the CSP. C2 adds risk-aware routing. Between trips, vehicle slip and rival encounters affect "
                  "realized cost and parcel handoff time. The simulator keeps completed work when scheduling again."),
    ], [
        paragraph(f"The ten-request check met {sum(r['passed'] for r in ordinary)} expected outcomes, with "
                  f"{sum(r['wrong_tool'] for r in ordinary)} wrong-tool choices, "
                  f"{sum(r['status'] == 'REJECTED' for r in ordinary)} rejected calls and "
                  f"{sum(r['status'] == 'ERROR' for r in ordinary)} provider errors. A schema and instance "
                  "validator rejects invalid stop IDs, unknown events and invented risk variables before execution. "
                  "Offline rules are deterministic. Scripted fault injections verify safeguards independently of live model quality."),
        *([paragraph(f"The separate {escape(data['live_provider'])} run passed {sum(r['passed'] for r in live)} "
                     f"of {len(live)} requests and recorded {sum(r['status'] == 'ERROR' for r in live)} provider errors. "
                     "The live trace includes these errors and all responses received.")] if live else []),
    ])
    page()

    columns(top, [
        heading("IX. ETHICS AND SAFEGUARDS"),
        paragraph("Changing a route to avoid a high-risk road can protect one customer’s delivery while repeatedly "
                  "increasing distance, handoff time or service failure in another neighborhood. Recipients with "
                  "tight pickup windows, drivers whose routes are lengthened, and staff who handle complaints all "
                  "bear those costs. Average on-time rates can conceal repeated delays at an individual stop."),
        paragraph("The model exposes risk evidence, delay probabilities and realized handoffs. The dashboard makes "
                  "parcel outcomes visible and reports pending jobs after a disruption. CSP rules prevent class "
                  "mismatches and over-capacity depot departures. Where no feasible assignment is found, the "
                  "simulator holds demand and records the shortfall instead of promising a delivery."),
        paragraph("A confident but invented dispatcher value can send a vehicle to an invalid stop or prompt "
                  "unnecessary recovery work. Tool arguments must pass a domain check before execution. User-facing "
                  "answers derive from verified tool outputs, and trace records make rejection and dispatch "
                  "decisions inspectable. Human review would be required before deploying such a policy on real roads."),
        paragraph("The risk model is based on synthetic observations. It should not be used to assign blame to a "
                  "driver or to downgrade a community’s service. Before field use, compare nominal and risk-aware "
                  "outcomes by stop and time window, investigate disproportionate failures, and validate the "
                  "estimated probabilities against appropriately collected data."),
        paragraph("In particular, a locally efficient detour is evidence of one better route, not evidence of a "
                  "better service policy. Evaluate changes across repeated matched days, track parcels held as well "
                  "as those dispatched, and inspect whether any apparent gain trades off against additional "
                  "interceptions or travel cost."),
    ], [
        heading("X. DEMONSTRATION AND LIMITATIONS"),
        paragraph("Open the Control Tower tab, run a normal day, select all assigned disruptions, and repeat. Inspect "
                  "the schedule, revised assignments, route and rival positions. Ask whether the east corridor is risky "
                  "to demonstrate an exact query, then request stop 99 to demonstrate an argument rejection."),
        paragraph("The local game approximates behavior outside its window. The fleet uses scheduled depot reload "
                  "waves with fixed travel budgets and a finite set of ordered trip templates. The simulator models "
                  "rival encounters separately for each trip. The experiments do not estimate real traffic probabilities."),
        paragraph("Run <font face='Courier'>python run_all.py --project</font> to reproduce tables, plots, raw daily "
                  "results, dispatcher traces and this report. The dashboard accepts a changed slip rate. "
                  "Use a configured live provider to evaluate language-model behavior beyond the offline tests."),
        heading("REFERENCES"),
        paragraph("[1] CS-370, <i>Smart City Delivery Control Tower</i>, semester-project brief and instance generator."),
        paragraph("[2] S. Russell and P. Norvig, <i>Artificial Intelligence: A Modern Approach</i>, 4th ed., 2021."),
        paragraph("[3] A. Ankan and A. Panda, “pgmpy: Probabilistic Graphical Models using Python,” SciPy, 2015."),
    ])
    page()
    canvas.save()
