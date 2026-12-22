"""Build the four-page, two-column OEL report from fresh experiment results."""

from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle

from delivery.stamp import MEMBERS, STAMP


WIDTH, HEIGHT = letter
MARGIN = 44
GUTTER = 18
BODY_WIDTH = WIDTH - 2 * MARGIN
COLUMN = (BODY_WIDTH - GUTTER) / 2
RIGHT = MARGIN + COLUMN + GUTTER
BODY = ParagraphStyle("Body", fontName="Times-Roman", fontSize=10, leading=12.2,
                      alignment=TA_JUSTIFY, spaceAfter=8)
HEADING = ParagraphStyle("Heading", parent=BODY, fontName="Times-Bold", alignment=TA_CENTER,
                         spaceBefore=5, spaceAfter=8)
CAPTION = ParagraphStyle("Caption", parent=BODY, fontSize=8, leading=9.5, alignment=TA_CENTER)
CELL = ParagraphStyle("Cell", parent=CAPTION, fontSize=8.3, leading=10)


def paragraph(content):
    return Paragraph(content, BODY)


def heading(content):
    return Paragraph(content, HEADING)


def block(canvas, x, top, width, *items):
    for item in items:
        top -= item.getSpaceBefore()
        actual_width, height = item.wrap(width, top - MARGIN)
        top -= height
        if top < MARGIN:
            raise ValueError(f"OEL report content overflows page {canvas.getPageNumber()}")
        item.drawOn(canvas, x, top, _sW=width - actual_width)
        top -= item.getSpaceAfter()
    return top


def figure(directory, name, caption, width=COLUMN):
    image = Image(str(directory / "figures" / f"{name}.png"), lazy=0)
    image.drawWidth = width
    image.drawHeight = width * image.imageHeight / image.imageWidth
    return image, Paragraph(f"{caption}<br/>{escape(STAMP)}", CAPTION)


def table(number, title, headers, rows, widths, padding=6):
    caption = Paragraph(f"TABLE {number}<br/>{escape(title)}<br/>{escape(STAMP)}", CAPTION)
    cells = [[Paragraph(f"<b>{escape(header)}</b>", CELL) for header in headers]]
    cells += [[Paragraph(escape(str(value)), CELL) for value in row] for row in rows]
    body = Table(cells, colWidths=widths, hAlign="CENTER")
    body.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEABOVE", (0, 0), (-1, 0), 0.7, colors.black),
        ("LINEBELOW", (0, 0), (-1, 0), 0.4, colors.black),
        ("LINEBELOW", (0, -1), (-1, -1), 0.7, colors.black),
        ("TOPPADDING", (0, 0), (-1, -1), padding),
        ("BOTTOMPADDING", (0, 0), (-1, -1), padding),
    ]))
    return caption, body, Spacer(1, 12)


def next_page(canvas, quick):
    canvas.setFont("Times-Roman", 8)
    canvas.drawString(MARGIN, 32, f"{'Preview  |  ' if quick else ''}CS-370 Artificial Intelligence OEL")
    canvas.drawRightString(WIDTH - MARGIN, 32, str(canvas.getPageNumber()))
    canvas.showPage()


def build_report(data, output):
    canvas = Canvas(str(output / "report.pdf"), pagesize=letter, invariant=True)
    canvas.setTitle("Autonomous Delivery Agent: Modelling and Route Planning")
    canvas.setAuthor(STAMP)
    city = data["city"]
    reflex = data["reflex"]
    fog = data["fog"]
    benchmark = data["cost_map"]
    quick = data["quick"]
    page_top = HEIGHT - MARGIN
    canvas.setFont("Times-Roman", 22)
    canvas.drawCentredString(WIDTH / 2, page_top, "Autonomous Delivery Agent")
    canvas.setFont("Times-Roman", 17)
    canvas.drawCentredString(WIDTH / 2, page_top - 24, "Modelling and Route Planning")
    canvas.setFont("Times-Roman", 10)
    canvas.drawCentredString(WIDTH / 2, page_top - 46, ", ".join(f"{name} ({cms})" for name, cms in MEMBERS))
    canvas.drawCentredString(WIDTH / 2, page_top - 60, "CS-370 Artificial Intelligence, Open Ended Lab")
    top = block(canvas, MARGIN, page_top - 82, BODY_WIDTH, paragraph(
        f"<b>Abstract—</b> We model multi-stop delivery on a CMS-seeded terrain grid, implement six search algorithms "
        f"and compare them on the canonical city and {data['scenario_count']} independent scenarios. "
        "We test an admissible heuristic combining a relaxed spanning tree and farthest-stop reach, evaluate "
        "the effect of removing a component, and demonstrate route execution under partial observation."
    ), paragraph("<b>Index Terms—</b> A*, heuristic search, PEAS, path planning, partial observability."))

    block(canvas, MARGIN, top, COLUMN,
          heading("I. PROBLEM MODELLING"),
          paragraph(f"<b>Instance.</b> City {escape(city['id'])} has a {city['size']} × {city['size']} grid, depot "
                    f"{city['start']} and stops {escape(str(city['stops']))}. "
                    f"Terrain entry costs are {escape(str(city['terrain']))}. The course generator supplies all "
                    "terrain, obstacles, and stops from the three CMS IDs."),
          paragraph("<b>Performance.</b> Deliver all parcels while minimising terrain and protected-crossing costs. "
                    "During execution, the number of completed deliveries and failed or repeated actions also matter."),
          paragraph("<b>Environment.</b> A grid city has four cardinal neighbours, obstacles, weighted terrain, "
                    "one-way streets, limited visibility and a fragile parcel. The courier operates alone in the OEL."),
          paragraph("<b>Actuators.</b> Move north, east, south or west. The simulator also permits waiting. "
                    "Entering a stop delivers its parcel automatically."),
          paragraph("<b>Sensors.</b> Own position, delivery state and nearby terrain and street direction. "
                    "The courier retains previously seen cells. Destination coordinates are known in advance."),
          paragraph("<b>Classification.</b> The online city is partially observable under fog, sequential because "
                    "actions affect future access and delivery state, static because terrain and street rules remain "
                    "fixed, discrete in position and action, and single-agent. Zero-slip planning is deterministic. "
                    "The online simulation is stochastic when movement slip is enabled."),
          *figure(output, "fog", "Fig. 1. Executed route with online fog replanning.", width=202))
    block(canvas, RIGHT, top, COLUMN,
          heading("II. AGENT AND WORLD REPRESENTATION"),
          paragraph("<b>Agent type.</b> A utility-based courier uses a model of the observed city and minimises "
                    "cost among routes that complete delivery. It revises its model as the observable area expands."),
          paragraph(f"<b>Reflex comparison.</b> The zero-slip reflex run {'completed' if reflex['success'] else 'failed'} "
                    f"after {reflex['steps']} steps. Outcome: {escape(str(reflex['reason'] or 'all parcels delivered'))}. "
                    f"Final positions: {escape(str(reflex['tail']))}. The baseline picks actions from local cues "
                    "without planning through obstacle detours."),
          *figure(output, "reflex", "Fig. 2. Simple reflex trajectory on the canonical city.", width=218),
          paragraph(f"<b>Vectorisation.</b> Nested Python loops and NumPy produced identical cost maps. Median "
                    f"time per map over seven batches of 300 builds was {benchmark['loop_ms']:.4f} ms for loops "
                    f"and {benchmark['numpy_ms']:.4f} ms for NumPy, a {benchmark['loop_ms']/benchmark['numpy_ms']:.2f}× "
                    "loop-to-NumPy ratio. Both methods use prepared representations of the same grid."))
    next_page(canvas, quick)

    consistency = data["consistency"]
    block(canvas, MARGIN, page_top, COLUMN,
          heading("III. SEARCH FORMULATION"),
          paragraph("<b>State and goal.</b> A state contains row, column, a delivered-parcel bitmask and the fragile "
                    "delivery flag when active. The depot and initial mask define the start. The goal is a full mask. "
                    "A legal cardinal move must respect bounds, obstacles and one-way street directions. Its cost is "
                    "the destination terrain cost plus any protected-crossing surcharge."),
          paragraph("<b>Fragile parcel.</b> The original rule prohibits mud and ford before the fragile delivery. "
                    "On the canonical grid this strands the vehicle in a road/grass region containing no stop. "
                    "The implemented variant instead charges eight extra units to enter mud or ford before delivery "
                    "of the first stop. The strict rule remains available. The variant requires instructor confirmation."),
          paragraph("<b>Fog.</b> The online planner builds a snapshot of the observed world. Unknown cells are assumed "
                    "passable at the cheapest terrain cost and unknown streets are assumed bidirectional. "
                    "Observed obstacles and directions override these estimates. Discovery triggers replanning. "
                    "The nominal comparisons on the following page hold the fully known map fixed across algorithms."),
          paragraph("<b>Algorithms.</b> BFS uses a FIFO frontier, UCS orders by cumulative path cost, "
                    "DLS uses depth-first search with a depth bound, and IDS increases the depth bound with on-path "
                    "cycle prevention. Greedy prioritises the heuristic, while A* prioritises path cost plus heuristic."),
          *figure(output, "bfs", "Fig. 3. Canonical BFS route."))
    block(canvas, RIGHT, page_top, COLUMN,
          heading("IV. CUSTOM HEURISTIC"),
          paragraph("<b>Relaxation.</b> Ignore one-way and fragility restrictions and their surcharges, but retain "
                    "obstacles and base entry costs. Let d(a,b) be the resulting directed distance. The graph allows "
                    "bidirectional movement, but costs can differ by direction because the destination determines cost."),
          paragraph("<b>Construction.</b> Let U be the undelivered stops and p the current position. Compute the "
                    "maximum d(p,u) over U and a spanning tree on p and U. Edges from p use d(p,u). Stop-to-stop edges "
                    "use min(d(u,v), d(v,u)). Use the larger bound and return zero at a goal."),
          paragraph("<b>Admissibility.</b> A feasible tour reaches each remaining stop, so its cost bounds the "
                    "farthest distance. Its first-visit order forms a spanning path. Each segment costs at least the "
                    "corresponding edge weight, including the directed first edge out of p. The minimum spanning "
                    "tree costs at most that spanning path. Taking the maximum preserves the lower bound."),
          paragraph(f"<b>Consistency.</b> A traversal of the canonical graph discovered {consistency['states']:,} "
                    f"states and checked {consistency['edges']:,} edges before goal termination. We measured "
                    f"{consistency['violations']:,} violations of h(s) ≤ c(s,s′) + h(s′), with maximum excess "
                    f"{consistency['max_gap']:.2f}. A* reopens states when it finds a cheaper path."),
          *figure(output, "astar", "Fig. 4. Canonical A* route."))
    next_page(canvas, quick)

    canonical_rows = [
        (r["algorithm"], r["status"], "N/A" if r["cost"] is None else f"{r['cost']:.0f}",
         r["expanded"], f"{r['runtime_ms']:.2f}", f"{r['peak_kib']:.2f}")
        for r in data["canonical"]
    ]
    summary_rows = [
        (r["algorithm"], r["solved"], r["cost"], r["expanded"], r["runtime_ms"], r["peak_kib"])
        for r in data["summary"]
    ]
    top = block(canvas, MARGIN, page_top, BODY_WIDTH,
                heading("V. EXPERIMENTS"),
                *table("I", "Canonical city, single deterministic run per algorithm",
                       ("Algorithm", "Status", "Path cost", "Nodes", "Time (ms)", "Peak KiB"),
                       canonical_rows, (72, 94, 80, 80, 100, 98)),
                *table("II", f"{data['scenario_count']} additional CMS-seeded cities, mean [95% CI]",
                       ("Algorithm", "Solved", "Path cost", "Nodes", "Time (ms)", "Peak KiB"),
                       summary_rows, (63, 50, 90, 111, 103, 107)))
    limits = "; ".join(f"{r['algorithm']} {r['limits']}" for r in data["summary"] if r["limits"])
    block(canvas, MARGIN, top, COLUMN,
          heading("A. Protocol"),
          paragraph("Each scenario uses the sorted CMS IDs plus a scenario token. All six algorithms receive the same "
                    "terrain layout, costs, stops and twist settings. BFS, UCS, Greedy and A* have a ceiling of 100,000 "
                    "expansions. DLS and IDS have depth 80 and a ceiling of 10,000 expansions per run. "
                    "The same algorithm configuration is used for the canonical city and the random scenarios."),
          paragraph("We use Student's t intervals. Cost averages use completed runs only. Nodes, time and memory "
                    "include incomplete runs. N/A denotes no observed solution costs. A single observation cannot "
                    "establish an interval."),
          paragraph("Search runtime is measured without allocation tracing. The identical search is rerun under "
                    "Python tracemalloc for peak allocated KiB. Prebuilt world and heuristic tables are outside "
                    "both measurements."))
    block(canvas, RIGHT, top, COLUMN,
          heading("B. Interpretation"),
          paragraph("BFS targets move count, while UCS and A* target path cost. The two route plots show how "
                    "different objectives can choose different roads. Greedy can finish quickly but has no "
                    "minimum-cost guarantee. A depth-first frontier uses little storage, but the search may spend "
                    "its expansion budget before it finds a route."),
          paragraph(f"<b>Unsolved outcomes.</b> {escape(limits or 'All random cases completed within the limits.')}"),
          paragraph(f"<b>Online fog run.</b> The planner initially saw {fog['initially_visible']} cells. The "
                    f"simulation used slip probability {city['slip']:.2f}, delivered {fog['delivered']} parcels in "
                    f"{fog['steps']} steps, and cost {fog['cost']:.1f}. It replanned {fog['replans']['fog_discovery']} "
                    f"times after fog discoveries and {fog['replans']['slip']} times after motion deviations."))
    next_page(canvas, quick)

    heuristic_rows = [(r["algorithm"], r["solved"], r["cost"], r["expanded"], r["runtime_ms"], r["peak_kib"])
                      for r in data["heuristics"]]
    memory_rows = [(r["budget"], r["algorithm"], r["solved"], r["expanded"], r["peak_kib"])
                   for r in data["memory"]]
    top = block(canvas, MARGIN, page_top, BODY_WIDTH,
                heading("VI. HEURISTIC COMPARISON AND ABLATION"),
                *table("III", "Heuristic baselines and removal of the farthest-stop component, mean [95% CI]",
                       ("Algorithm", "Solved", "Path cost", "Nodes", "Time (ms)", "Peak KiB"),
                       heuristic_rows, (98, 45, 86, 100, 94, 101)),
                *table("IV", "Stored-record limits across five single-stop fixtures, mean [95% CI]",
                       ("Record budget", "Algorithm", "Solved", "Nodes", "Peak KiB"),
                       memory_rows, (90, 80, 68, 144, 142)))
    weighted = data["weighted"]
    if weighted:
        best, worse = weighted["optimal"], weighted["variant"]
        gap = 100 * (worse["cost"] - best["cost"]) / best["cost"]
        weighted_text = (
            f"On {worse['instance']}, {worse['algorithm']} ran in {worse['runtime_ms']:.2f} ms "
            f"versus {best['runtime_ms']:.2f} ms for A*. It returned cost {worse['cost']:.0f} versus "
            f"{best['cost']:.0f}, a {gap:.2f}% suboptimality gap. Scaling an admissible bound by a "
            "factor above one can destroy its lower-bound guarantee."
        )
    else:
        weighted_text = "This run did not measure a case that was both faster and more costly."
    block(canvas, MARGIN, top, COLUMN,
          heading("A. Baselines and Weighted A*"),
          paragraph("Manhattan uses the distance to the nearest remaining stop times the cheapest entry cost. "
                    "The farthest baseline uses the maximum relaxed distance alone. Removing that term from the "
                    "custom heuristic leaves the MST-only ablation. Table III uses paired scenarios to keep city "
                    "difficulty comparable."),
          paragraph(weighted_text),
          heading("B. Memory Limit"),
          paragraph("A* stores frontier and best-cost records. IDS stores the current DFS path and checks predecessor "
                    "states to avoid cycling on that path. The same record ceilings are imposed on both algorithms. "
                    "Peak Python allocation is reported separately because equal record counts need not consume "
                    "equal memory."))
    block(canvas, RIGHT, top, COLUMN,
          heading("VII. REPRODUCTION AND CONCLUSION"),
          paragraph("Run <font face='Courier'>python run_all.py</font> to regenerate this report, all figures and "
                    "the raw measurements. Outputs are grouped under <font face='Courier'>results/oel/</font>. "
                    "The CLI permits a stop, a terrain price or a twist to be changed for the viva."),
          paragraph("Exact search gives a controlled comparison on the known nominal city. The online agent continues "
                    "to revise its route when fog reveals cheaper terrain, blocked routes or one-way restrictions. "
                    "Peak-memory limits can reverse the relative usefulness of best-first and depth-first search."),
          heading("REFERENCES"),
          paragraph("[1] S. Russell and P. Norvig, <i>Artificial Intelligence: A Modern Approach</i>, "
                    "4th ed. Pearson, 2021."),
          paragraph("[2] P. E. Hart, N. J. Nilsson, and B. Raphael, “A formal basis for the heuristic "
                    "determination of minimum cost paths,” <i>IEEE Trans. Syst. Sci. Cybern.</i>, 1968."),
          paragraph("[3] CS-370, <i>Open Ended Lab: Autonomous Delivery Agent, Modelling and Route Planning</i>, "
                    "course brief and instance generator."))
    next_page(canvas, quick)
    canvas.save()
