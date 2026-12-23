# CS-370 AI Open Ended Lab: Autonomous Delivery Agent

**Group Stamp:** `Abdul Mohiz (534658) | Alyan Khan (534664) | Ammar Hassan (534672)`

**Canonical Instance:** `79d1e83c` (22×22 grid, five delivery stops, assigned twists `fog_partial_observability` and `one_way_streets`)

This repository includes the three-page **Modelling and Route Planning** OEL and the extended semester-project experiments. The OEL report is [report/oel.pdf](report/oel.pdf).

## Smart City Delivery Control Tower

Run the semester-project experiments with `python run_all.py --project`. The command generates the report, figures, tables, validated dispatcher traces and the normal-day replay under `results/project/`. The submission copy is [report/semester_project.pdf](report/semester_project.pdf). Use `--quick` for a reduced preview or `--set slip_probability=0.0` for a viva parameter change.

The supplied instructor generator is available at the repository root and under `instructor/`. Running `python oel_instance.py --project 534658 534664 534672` reproduces the extension for city `79d1e83c`. The project runner loads that same extension by default. To use exported JSON, pass `--project-settings PATH`.

Start the Streamlit application with `streamlit run delivery/ui/app.py` and open **4. Control Tower**. Run a normal day, then select **All assigned disruptions** to see the depot outage, rush parcels and rival swarm trigger revised schedules. Select a trip to replay the courier and rival, or ask the dispatcher “Is the east corridor risky now?” and “Deliver stop 3 first.” Offline mode requires no API key. **Live model** and `python run_all.py --project --llm-mode live` use the configured OpenAI-compatible provider.

The assigned instance has 50 daily parcels, 125 stress-test parcels, five vehicles of capacity five, twelve slots and two charging bays. Each reserved vehicle can reload between successive trips inside its slot. Route templates are checked against OEL travel costs before they become available to the CSP. The experiments report any unresolved demand after disruptions, rather than silently extending time windows.

The dashboard opens in **3D city** mode. Drag to orbit, scroll to zoom, right-drag to pan, or choose **Top view**. Numbered markers identify delivery stops, **D** marks the depot, **C** marks the courier, and **R** marks the rival. Use the map’s replay controls to scrub or replay a recorded route. The same grid and simulator supply both views. Select **2D map** in the sidebar to switch views. The viewer also falls back to a 2D canvas when WebGL is unavailable.

The Three.js bundle is included in the repository and loads locally. To rebuild it after editing the viewer, run `npm ci` and `npm run build` from `delivery/ui/viewer/`.

For the live demonstration, spend about two minutes on a normal day and trip replay, two minutes on the three disruptions and revised schedule, and one minute on the risk or routing dispatcher. In the technical walkthrough, show the OEL route interface, one CSP domain, a Bayesian evidence query, and the paired configuration results.

---

## 1. Environment Setup & Installation

### Prerequisites
- **Python:** Use Python 3.12 with the pinned requirements.
- **Package manager:** `uv` (recommended) or standard `python` + `pip`

### Recommended Setup (`uv`)
```bash
uv sync --locked --python 3.12
```

### Standard `pip` Setup
**Windows (PowerShell):**
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt -c constraints.txt
```

**Linux / macOS:**
```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt -c constraints.txt
```

---

## 2. Quickstart (CLI & Tests)

Run the fast unit/integration test suite:
```bash
pytest -q
```

Run the full suite including clean-clone reproducibility (`@pytest.mark.slow`):
```bash
pytest -m slow -q
```

Inspect the canonical instance, certify feasibility, or run a live-parameter override:
```bash
python -m delivery.cli instance
python -m delivery.cli certify
python -m delivery.cli plan --oel --algo astar --heuristic own
python -m delivery.cli rerun --oel --algo astar --set terrain_cost=road:5 --json
python -m delivery.cli rerun --oel --algo astar --set "delivery_stops=22,13;18,22;32,2" --json
```

---

## 3. One-Command Reproduction Pipeline

```bash
python run_all.py
python run_all.py --quick
```

The default run benchmarks all six algorithms on the canonical city and 20 additional CMS-seeded scenarios, tests consistency, compares heuristic baselines, runs the memory-budget and ablation experiments, and generates the report. It uses no API keys. Tables, plots, raw measurements and the generated report go in `results/oel/`. A default full run also refreshes `report/oel.pdf`. The three-scenario preview writes to `results/quick/oel/`.

All six algorithms share a deterministic, fully revealed benchmark graph. The report also records a stochastic execution run with replanning. The OEL configuration uses the instructor-approved protected-crossing rule with a surcharge before delivery. See [the twist proposal](docs/third_twist.md).

The extended rival and dispatcher pipeline is available via `python run_all.py --extended`. Use `--only STAGE1,STAGE2` for individual extended stages. The dispatcher requires a matching local replay cache or a configured live provider via `--llm-mode live`.

---

## 4. Interactive UI (Streamlit)

Launch the stamped four-tab Streamlit application:
```bash
streamlit run delivery/ui/app.py
```

- **Tab 1 — Planning & Execution:** Run `astar`, `ucs`, `greedy`, `bfs`, `dls`, or `ids` with `own`/`b2`/`b1`/`zero` heuristics, toggle twists, modify start/slip/depth, and animate `Step`/`Play`/`Reset`.
- **Tab 2 — Rival Game:** Play full stochastic games against the assigned `interceptor` rival with default or tuned evaluation weights (`config/tuned_weights.json`), displaying W/D/L and replans.
- **Tab 3 — LLM Dispatcher:** Run requests in `mock` or `live` mode with argument validation and a Sense–Reason–Act trace. Select **Add Interceptor rival** to watch the rival pursue the courier on the city map.
- **Tab 4 — Control Tower:** Compare C0, C1 and C2, run the assigned disruption scenarios, and inspect trip routes, schedules and delay probabilities.

See [the assignment verification](docs/verification.md) for the checks run on the assigned city and their results.

---

## 5. Canonical Instance Regeneration & Source Discrepancy (D14)

Regenerate the canonical instance directly from the unmodified instructor script `oel_instance.py` using the group's real CMS IDs:
```bash
python oel_instance.py 534658 534664 534672
python -m delivery.cli instance --cms 534658 534664 534672 --save
```

The brief lists 4–6 delivery stops. The instructor script can generate 3–6, and the canonical instance has four. The scenario experiments support the generator’s full range.

---

## 6. Repository Structure

- `oel_instance.py`: Unmodified instructor instance generator (SHA-256 pinned).
- `run_all.py`: Dependency-aware single-command reproduction pipeline.
- `delivery/`: Core package (`world/`, `twists/`, `search/`, `heuristics/`, `sim/`, `game/`, `agents/`, `llm/`, `experiments/`, `ui/`, `cli.py`, `stamp.py`).
- `config/`: Group members (`members.json`), tuned rival weights (`tuned_weights.json`), and LLM request suite.
- `instances/`: Saved canonical instance JSON.
- `tests/`: Unit, integration, contract, UI, and clean-clone reproducibility tests.
- `docs/`: Technical specs (`transition_model.md`, `decisions.md`, `source_audit.md`, `viva_live_changes.md`, `failure_analysis.md`).
- `results/`: Stamped official tables, figures, `numbers.json`, and `MANIFEST.json`.
- `report/oel.pdf`: Submission report for the route-planning OEL. The semester project report is also in `report/`.

---

## 7. Known Limitations, Ethics & AI-Assistance Disclosure

- **Known Limitations:** Part B planners and Part C Minimax/Alpha-Beta assume deterministic transitions and do not model stochastic slip ($p=0.23$) during lookahead (handled via simulator slip-triggered replanning). The reduced game operates on a local Chebyshev window ($r=4$), so boundary exits are approximated. Live LLM calls remain subject to provider rate limits and nondeterminism (mitigated via `replay` cache and argument validation).
- **Ethics & Safeguards:** See `docs/failure_analysis.md` and the IEEE report ethics section for analysis of wrong-parcel/hallucinated-argument risks and implemented safeguards (argument validation, deterministic A\* fallback, resource caps, and stamped audit traces).
- **AI-Assistance Disclosure:** AI coding assistance was used during development for implementation scaffolding, test generation, and documentation; each member is responsible for reviewing the code and explaining it during the viva.
