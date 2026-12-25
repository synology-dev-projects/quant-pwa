import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.host_only

_parents = Path(__file__).resolve().parents
if len(_parents) <= 3 or not (_parents[3] / "scripts" / "task_manager.py").exists():
    pytest.skip("workspace scripts/task_manager.py not present in container environment", allow_module_level=True)

FLEET_ROOT = _parents[3]
TASK_MANAGER_SCRIPT = FLEET_ROOT / "scripts" / "task_manager.py"


def _run_tm(args):
    return subprocess.run(
        [sys.executable, str(TASK_MANAGER_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _setup_tasks_dir(tmp_path: Path):
    base = tmp_path / "quant-architecture" / "tasks"
    for cat in ("features", "enhancements", "bugs"):
        for state in ("active", "completed"):
            (base / cat / state).mkdir(parents=True, exist_ok=True)
    return base


def test_create_auto_id_and_legacy_orphan_board_sync(tmp_path: Path):
    tasks_dir = _setup_tasks_dir(tmp_path)

    # Create a legacy ticket without YAML frontmatter (mimics ENH-005)
    legacy_file = tasks_dir / "enhancements" / "active" / "ENH-005-blast-radius.md"
    legacy_file.write_text(
        "# ENH-005: Blast-Radius Hard Escalation Triggers\n\n"
        "## Metadata\n"
        "- **ID**: `ENH-005`\n"
        "- **Priority**: 🟠 **P2**\n"
        "- **Status**: Backlog\n"
        "- **Components**: `protocol_graph.py`, `governance`\n",
        encoding="utf-8",
    )

    res = _run_tm([
        "create",
        "--workspace-root", str(tmp_path),
        "--category", "enhancement",
        "--title", "Add ratchet linter",
        "--priority", "P2",
        "--components", "quant-pwa,common-lib",
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    created = json.loads(res.stdout)
    assert created["id"] == "ENH-006"

    board = (tasks_dir / "BOARD.md").read_text(encoding="utf-8")
    assert "ENH-005" in board
    assert "ENH-006" in board
    assert "Blast-Radius Hard Escalation Triggers" in board
    assert "| **Active / Backlog** | 0 | 2 | 0 | **2** |" in board


def test_claim_collision_blocks_second_parallel_session(tmp_path: Path):
    _setup_tasks_dir(tmp_path)
    _run_tm([
        "create",
        "--workspace-root", str(tmp_path),
        "--category", "bug",
        "--id", "BUG-010",
        "--title", "Fix zero division",
    ])

    first = _run_tm(["claim", "--workspace-root", str(tmp_path), "--id", "BUG-010", "--branch", "fix/BUG-010-a"])
    assert first.returncode == 0, first.stdout + first.stderr

    # Second session tries to claim same ticket without --force -> blocked!
    second = _run_tm(["claim", "--workspace-root", str(tmp_path), "--id", "BUG-010", "--branch", "fix/BUG-010-b"])
    assert second.returncode != 0
    payload = json.loads(second.stdout)
    assert payload["stage"] == "claim_collision"

    # Explicit --force overrides cleanly
    forced = _run_tm(["claim", "--workspace-root", str(tmp_path), "--id", "BUG-010", "--branch", "fix/BUG-010-b", "--force"])
    assert forced.returncode == 0, forced.stdout + forced.stderr


def test_stage_and_complete_lifecycle_moves_ticket_and_updates_board(tmp_path: Path):
    tasks_dir = _setup_tasks_dir(tmp_path)
    _run_tm([
        "create",
        "--workspace-root", str(tmp_path),
        "--category", "enhancement",
        "--id", "ENH-010",
        "--title", "Live quote feed",
    ])

    assert _run_tm(["claim", "--workspace-root", str(tmp_path), "--id", "ENH-010", "--branch", "feat/ENH-010"]).returncode == 0
    board_claimed = (tasks_dir / "BOARD.md").read_text(encoding="utf-8")
    assert "In Progress" in board_claimed

    assert _run_tm(["stage", "--workspace-root", str(tmp_path), "--id", "ENH-010", "--sha", "abc1234"]).returncode == 0
    board_staged = (tasks_dir / "BOARD.md").read_text(encoding="utf-8")
    assert "Staged" in board_staged
    assert "abc1234" in board_staged

    comp = _run_tm(["complete", "--workspace-root", str(tmp_path), "--id", "ENH-010", "--release", "v1.4.0"])
    assert comp.returncode == 0, comp.stdout + comp.stderr
    completed_file = tasks_dir / "enhancements" / "completed" / "ENH-010-live-quote-feed.md"
    assert completed_file.exists()
    board_done = (tasks_dir / "BOARD.md").read_text(encoding="utf-8")
    assert "| **Completed / Done** | 0 | 1 | 0 | **1** |" in board_done
    assert "v1.4.0" in board_done


def test_purpose_gate_blocks_missing_or_defer_and_passes_ship(tmp_path: Path):
    _setup_tasks_dir(tmp_path)
    _run_tm([
        "create",
        "--workspace-root", str(tmp_path),
        "--category", "feature",
        "--id", "FEAT-099",
        "--title", "Shiny redundant widget",
    ])

    # Missing intention fields + PENDING verdict -> BLOCKED
    chk1 = _run_tm(["check-purpose", "--workspace-root", str(tmp_path), "--id", "FEAT-099"])
    assert chk1.returncode != 0
    assert "Missing mandatory intention fields" in json.loads(chk1.stdout)["message"]

    # Populated fields but verdict DEFER -> BLOCKED
    _run_tm([
        "judge",
        "--workspace-root", str(tmp_path),
        "--id", "FEAT-099",
        "--verdict", "DEFER",
        "--problem", "Minor annoyance",
        "--impact-text", "Saves 10s once a month",
        "--frequency", "monthly",
        "--maintenance", "high - new scraper",
        "--notes", "Existing route already covers 80%.",
    ])
    chk2 = _run_tm(["check-purpose", "--workspace-root", str(tmp_path), "--id", "FEAT-099"])
    assert chk2.returncode != 0
    assert "DEFER" in json.loads(chk2.stdout)["message"]

    # Verdict SHIP -> PASSED
    _run_tm([
        "judge",
        "--workspace-root", str(tmp_path),
        "--id", "FEAT-099",
        "--verdict", "SHIP",
        "--notes", "Validated daily workflow need.",
    ])
    chk3 = _run_tm(["check-purpose", "--workspace-root", str(tmp_path), "--id", "FEAT-099"])
    assert chk3.returncode == 0
    assert "PASSED" in json.loads(chk3.stdout)["message"]
