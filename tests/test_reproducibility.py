"""Clean-clone and determinism reproducibility test (M11.2).

Marked @pytest.mark.slow. Copies the repository to a temporary directory without
.env, creates a fresh virtual environment, installs pinned dependencies, runs
`python run_all.py --quick` twice, and verifies canonical non-timing outputs match.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _copy_clean_repo(dst: Path) -> None:
    def _ignore(directory: str, names: list[str]) -> set[str]:
        rel = Path(directory).relative_to(PROJECT_ROOT) if Path(directory) != PROJECT_ROOT else Path(".")
        ignored = set()
        for name in names:
            if name in {".venv", ".git", ".pytest_cache", "__pycache__", ".env"} or (
                rel == Path(".") and name == "results"
            ):
                ignored.add(name)
        return ignored

    shutil.copytree(PROJECT_ROOT, dst, ignore=_ignore)
    assert not (dst / ".env").exists(), ".env must not be copied to clean-clone test"


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


@pytest.mark.slow
def test_clean_clone_quick_reproducibility(tmp_path: Path):
    """Two clean quick runs without .env reproduce identical canonical non-timing outputs."""
    clone_dir = tmp_path / "clean_repo"
    _copy_clean_repo(clone_dir)

    venv_dir = tmp_path / "clean_venv"
    uv_bin = shutil.which("uv")
    if uv_bin:
        subprocess.run([uv_bin, "sync", "--locked", "--python", sys.executable], cwd=clone_dir, check=True)
        py = _venv_python(clone_dir / ".venv")
    else:
        subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
        py = _venv_python(venv_dir)
        subprocess.run(
            [str(py), "-m", "pip", "install", "-r", "requirements.txt", "-c", "constraints.txt"],
            cwd=str(clone_dir),
            check=True,
        )

    env = os.environ.copy()
    env.pop("OPENAI_API_KEY", None)
    env.pop("GROQ_API_KEY", None)
    env["PYTHONHASHSEED"] = "0"

    output = clone_dir / "results" / "quick" / "oel"
    snapshots = []
    for _ in range(2):
        subprocess.run([str(py), "run_all.py", "--quick"], cwd=clone_dir, env=env, check=True)
        data = json.loads((output / "numbers.json").read_text(encoding="utf-8"))
        assert data["scenario_count"] == 3
        assert (output / "report.pdf").read_bytes().startswith(b"%PDF")
        for image in ("bfs", "astar", "fog", "reflex"):
            assert (output / "figures" / f"{image}.png").stat().st_size > 0

        measurements = {}
        for name in ("search_runs", "heuristic_runs", "weighted_runs", "memory_budget_runs"):
            with (output / "tables" / f"{name}.csv").open(encoding="utf-8", newline="") as stream:
                assert next(stream).strip() == f"# {data['stamp']}"
                measurements[name] = [
                    {k: v for k, v in row.items() if k not in {"runtime_ms", "peak_kib"}}
                    for row in csv.DictReader(stream)
                ]
        assert len(measurements["search_runs"]) == 24
        snapshots.append((data["city"], data["consistency"], data["fog"], data["reflex"], measurements))

    assert snapshots[0] == snapshots[1]
