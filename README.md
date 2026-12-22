# CS-370 AI Open Ended Lab: Autonomous Delivery Agent

**Group Stamp:** `Muhammad Waleed Ahmed (513303) | Ahmad Raza (522356) | Ali Hamza (514549)`  
**Canonical Instance:** `432382d9` (22×22 grid, five delivery stops, assigned twists `fog_partial_observability` and `one_way_streets`)

This repository includes the three-page **Modelling and Route Planning** OEL and the extended semester-project experiments. The OEL report is [report/oel.pdf](report/oel.pdf).

## Smart City Delivery Control Tower

Run the semester-project experiments with `python run_all.py --project`. The command generates the report, figures, tables, validated dispatcher traces and the normal-day replay under `results/project/`. The submission copy is [report/semester_project.pdf](report/semester_project.pdf). Use `--quick` for a reduced preview or `--set slip_probability=0.0` for a viva parameter change.

The attached instructor generator is archived separately at `instructor/oel_instance.py`. Running `python instructor/oel_instance.py --project 513303 522356 514549` reproduces the extension for city `432382d9`. The project runner loads that same extension by default. To use exported JSON, pass `--project-settings PATH`. The original OEL generator remains available at the repository root.

Start the Streamlit application with `streamlit run delivery/ui/app.py` and open **4. Control Tower**. Run a normal day, then select **All assigned disruptions** to see the closure, rush parcels and breakdown trigger revised schedules. Select a trip to replay the courier and rival, or ask the dispatcher “Is the east corridor risky now?” and “Deliver stop 3 first.” Offline mode requires no API key. **Live model** and `python run_all.py --project --llm-mode live` use the configured OpenAI-compatible provider.

The assigned instance has 60 daily parcels, 134 stress-test parcels, four vehicles of capacity four, eight slots and two charging bays. Each reserved vehicle can reload between successive trips inside its slot. Route templates are checked against OEL travel costs before they become available to the CSP. The experiments report any unresolved demand after disruptions, rather than silently extending time windows.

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
python -m delivery.cli rerun --oel --algo astar --set "delivery_stops=5,15;16,1;15,12;9,7" --json
```

---

## 3. One-Command Reproduction Pipeline

```bash
python run_all.py
python run_all.py --quick
```

The default run benchmarks all six algorithms on the canonical city and 20 additional CMS-seeded scenarios, tests consistency, compares heuristic baselines, runs the memory-budget and ablation experiments, and generates the report. It uses no API keys. Tables, plots, raw measurements and the generated report go in `results/oel/`. A default full run also refreshes `report/oel.pdf`. The three-scenario preview writes to `results/quick/oel/`.

All six algorithms share a deterministic, fully revealed benchmark graph. The report also records an online run where the courier only plans with observed cells and estimated terrain outside its view. The original strict fragile-parcel rule is infeasible on the seeded city. The OEL configuration runs a protected-crossing variant with a surcharge before delivery. Its instructor approval is pending. See [the twist proposal](docs/third_twist.md).

The extended rival and dispatcher pipeline is available via `python run_all.py --extended`. Use `--only STAGE1,STAGE2` for individual extended stages. The dispatcher requires a matching local replay cache or a configured live provider via `--llm-mode live`.

---

## 4. Interactive UI (Streamlit)

Launch the stamped 3-tab Streamlit application:
```bash
streamlit run delivery/ui/app.py
```

- **Tab 1 — Planning & Execution:** Run `astar`, `ucs`, `greedy`, `bfs`, `dls`, or `ids` with `own`/`b2`/`b1`/`zero` heuristics, toggle twists, modify start/slip/depth, and animate `Step`/`Play`/`Reset`.
- **Tab 2 — Rival Game:** Play full stochastic games against the `chaser` rival with default or tuned evaluation weights (`config/tuned_weights.json`), displaying W/D/L and replans.
- **Tab 3 — LLM Dispatcher:** Dispatch natural-language requests in `mock`, `replay`, or `live` mode with pre-execution argument validation and Sense–Reason–Act trace inspection.

See [`docs/viva_live_changes.md`](docs/viva_live_changes.md) for measured live-change drill timings (all ~2.5 s end-to-end).

---

## 5. Canonical Instance Regeneration & Source Discrepancy (D14)

Regenerate the canonical instance directly from the unmodified instructor script `oel_instance.py` using the group's real CMS IDs:
```bash
python oel_instance.py 513303 522356 514549
python -m delivery.cli instance --cms 513303 522356 514549 --save
```

The brief lists 4–6 delivery stops. The instructor script can generate 3–6, and the canonical instance has five. The scenario experiments support the generator’s full range.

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
- `report/oel.pdf`: Submission report for the route-planning OEL. The extended project retains its LaTeX and Word reports in `report/`.

---

## 7. Known Limitations, Ethics & AI-Assistance Disclosure

- **Known Limitations:** Part B planners and Part C Minimax/Alpha-Beta assume deterministic transitions and do not model stochastic slip ($p=0.23$) during lookahead (handled via simulator slip-triggered replanning). The reduced game operates on a local Chebyshev window ($r=4$), so boundary exits are approximated. Live LLM calls remain subject to provider rate limits and nondeterminism (mitigated via `replay` cache and argument validation).
- **Ethics & Safeguards:** See `docs/failure_analysis.md` and the IEEE report ethics section for analysis of wrong-parcel/hallucinated-argument risks and implemented safeguards (argument validation, deterministic A\* fallback, resource caps, and stamped audit traces).
- **AI-Assistance Disclosure:** AI coding assistance was used during development for implementation scaffolding, test generation, and documentation; all group members have reviewed the codebase and can explain every module and line during the viva.
