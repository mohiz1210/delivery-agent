"""Verify the supplemental report exporter independently of checked-in results."""

import pandas as pd

from delivery.experiments import numbers
from delivery.stamp import STAMP, save_table


def test_experiment_contract_and_numbers_export(tmp_path, monkeypatch):
    results = tmp_path / "results"
    tables = results / "tables"
    report = tmp_path / "report"
    monkeypatch.setattr(numbers, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(numbers, "REPORT_DIR", report)
    monkeypatch.setattr(numbers, "get_results_dir", lambda: results)
    monkeypatch.setattr(numbers, "get_tables_dir", lambda: tables)

    data = {
        "partA_reflex_scenarios": [{"Success": True}] * 30,
        "partB_heuristics_raw": [
            {"algo": algorithm, "heuristic": heuristic, "expanded_nodes": 12, "cost": 5}
            for algorithm, heuristic in (("ucs", "zero"), ("astar", "own"), ("astar", "b2"))
        ] * 30,
        "partC_pruning_raw": [
            {"pos_idx": idx, "depth": 6, "ordering": "own", "ab_evaluations": 2, "saved_vs_mm_pct": 50}
            for idx in range(200)
        ],
        "partC_games_raw": [{"config": mode, "win": True, "cost": 5}
                            for mode in ("Tuned Weights", "Default Weights")] * 30,
        "partD_llm_raw": [{"mode": mode, "request_id": idx, "passed": True}
                          for idx in range(20) for mode in ("ReAct_WithValidation", "ReAct_NoValidation")],
        "ablation_raw": [{"component": mode, "expanded": 12} for mode in ("MST-Only", "Full Own")] * 30,
    }
    for name, rows in data.items():
        save_table(pd.DataFrame(rows), name, output_dir=tables)

    payload = numbers.export_numbers()
    assert all(payload["completeness"].values())
    assert payload["full"]["partD_requests"] == 20
    assert all((tmp_path / path).is_file() for path in payload["provenance"].values())
    assert STAMP in (report / "generated_numbers.tex").read_text(encoding="utf-8")
    assert (results / "numbers.json").is_file()
