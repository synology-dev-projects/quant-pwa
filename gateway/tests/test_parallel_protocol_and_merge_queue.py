import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.host_only

_parents = Path(__file__).resolve().parents
if len(_parents) <= 3 or not (_parents[3] / "scripts" / "merge_queue.py").exists():
    pytest.skip("workspace scripts/merge_queue.py not present in container environment", allow_module_level=True)

FLEET_ROOT = _parents[3]
MERGE_QUEUE_SCRIPT = FLEET_ROOT / "scripts" / "merge_queue.py"
PROTOCOL_GRAPH_SCRIPT = FLEET_ROOT / "quant-pwa" / "scripts" / "protocol_graph.py"


def _git(cmd, cwd: Path):
    res = subprocess.run(
        ["git", *cmd],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _init_temp_repo(tmp_path: Path):
    repo = tmp_path / "demo-repo"
    repo.mkdir()
    _git(["init", "-b", "develop2"], repo)
    _git(["config", "user.email", "test@quant.local"], repo)
    _git(["config", "user.name", "Quant Tester"], repo)

    (repo / ".gitignore").write_text(".worktrees/\n.protocol_states/\n", encoding="utf-8")
    (repo / "calc.py").write_text(
        "def compute_ratio(a, b):\n"
        "    return a / b\n\n"
        "def label_status(val):\n"
        "    return 'OK' if val >= 0 else 'LOW'\n",
        encoding="utf-8",
    )
    tests_dir = repo / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_base.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
        "from calc import compute_ratio, label_status\n\n"
        "def test_ratio():\n"
        "    assert compute_ratio(10, 2) == 5\n\n"
        "def test_label():\n"
        "    assert label_status(1) == 'OK'\n",
        encoding="utf-8",
    )
    _git(["add", "."], repo)
    _git(["commit", "-m", "chore: initial repo"], repo)
    return repo


def _create_worktree(tmp_path: Path, repo: Path, task_id: str, prefix: str = "fix") -> Path:
    wt = tmp_path / ".worktrees" / repo.name / task_id
    wt.parent.mkdir(parents=True, exist_ok=True)
    _git(["worktree", "add", "-b", f"{prefix}/{task_id}", str(wt), "develop2"], repo)
    return wt


def _write_passing_protocol_state(repo: Path, task_id: str, task_name: str, wtype: str = "bug"):
    states_dir = repo / ".protocol_states"
    states_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "workflow_id": f"WF-TEST-{task_id}",
        "task_id": task_id,
        "workflow_type": wtype,
        "task_name": task_name,
        "active_node": "PHASE_5_STAGING",
        "guards": {
            "plan_approved": True,
            "red_state_verified": wtype == "bug",
            "green_state_verified": wtype == "bug",
            "adversarial_audit_passed": True,
            "staging_verified": False,
            "production_authorized": False,
        },
    }
    (states_dir / f"{task_id}.json").write_text(json.dumps(state), encoding="utf-8")


def _run_mq(args):
    return subprocess.run(
        [sys.executable, str(MERGE_QUEUE_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_parallel_protocol_states_are_isolated_and_legacy_untouched(tmp_path: Path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("protocol_graph_mod", PROTOCOL_GRAPH_SCRIPT)
    pg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pg)

    monkeypatch.setattr(pg, "STATE_FILE", tmp_path / ".protocol_state.json")
    monkeypatch.setattr(pg, "STATES_DIR", tmp_path / ".protocol_states")
    monkeypatch.setattr(pg, "ACTIVE_TASK_ID", None)
    monkeypatch.setattr(pg, "ACTIVE_WORKTREE", None)
    monkeypatch.delenv("QUANT_PROTOCOL_TASK", raising=False)

    legacy = {"workflow_id": "LEGACY-1", "task_name": "legacy-task", "guards": {}}
    pg.save_state(legacy)

    pg.save_state({"workflow_id": "WF-A", "task_name": "fix-a", "guards": {}}, task_id="fix-a")
    pg.save_state({"workflow_id": "WF-B", "task_name": "fix-b", "guards": {}}, task_id="fix-b")

    assert pg.get_current_state()["workflow_id"] == "LEGACY-1"
    assert pg.get_current_state(task_id="fix-a")["workflow_id"] == "WF-A"
    assert pg.get_current_state(task_id="fix-b")["workflow_id"] == "WF-B"
    assert (tmp_path / ".protocol_states" / "fix-a.json").exists()
    assert (tmp_path / ".protocol_states" / "fix-b.json").exists()


def test_merge_queue_aborts_cleanly_on_textual_conflict(tmp_path: Path):
    repo = _init_temp_repo(tmp_path)
    wt_a = _create_worktree(tmp_path, repo, "task-a")
    wt_b = _create_worktree(tmp_path, repo, "task-b")

    (wt_a / "calc.py").write_text(
        "def compute_ratio(a, b):\n"
        "    return a / b if b else 0\n\n"
        "def label_status(val):\n"
        "    return 'OK' if val >= 0 else 'LOW'\n",
        encoding="utf-8",
    )
    _git(["add", "calc.py"], wt_a)
    _git(["commit", "-m", "fix: zero guard"], wt_a)
    _write_passing_protocol_state(repo, "task-a", "zero guard")

    (wt_b / "calc.py").write_text(
        "def compute_ratio(a, b):\n"
        "    return a / b if b else -1\n\n"
        "def label_status(val):\n"
        "    return 'OK' if val >= 0 else 'LOW'\n",
        encoding="utf-8",
    )
    _git(["add", "calc.py"], wt_b)
    _git(["commit", "-m", "fix: alt zero guard"], wt_b)
    _write_passing_protocol_state(repo, "task-b", "alt zero guard")

    res_a = _run_mq(["land", "--workspace-root", str(tmp_path), "--repo", repo.name, "--task-id", "task-a"])
    assert res_a.returncode == 0, res_a.stdout + res_a.stderr

    head_after_a = _git(["rev-parse", "develop2"], repo)
    res_b = _run_mq(["land", "--workspace-root", str(tmp_path), "--repo", repo.name, "--task-id", "task-b"])
    assert res_b.returncode != 0
    payload_b = json.loads(res_b.stdout)
    assert payload_b["stage"] == "rebase_conflict"
    assert _git(["rev-parse", "develop2"], repo) == head_after_a
    assert wt_b.exists()


def test_merge_queue_catches_semantic_clash_after_rebase(tmp_path: Path):
    repo = _init_temp_repo(tmp_path)
    wt_a = _create_worktree(tmp_path, repo, "fix-a")
    wt_b = _create_worktree(tmp_path, repo, "fix-b")

    # Task A adds a permanent repro test asserting label_status(0) == 'OK'
    (wt_a / "tests" / "test_reproduce_fix_a.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
        "from calc import label_status\n\n"
        "def test_zero_is_ok():\n"
        "    assert label_status(0) == 'OK'\n",
        encoding="utf-8",
    )
    _git(["add", "."], wt_a)
    _git(["commit", "-m", "fix: lock zero label"], wt_a)
    _write_passing_protocol_state(repo, "fix-a", "lock zero label")

    # Task B edits a different line (no git conflict!) but breaks Task A's repro test
    (wt_b / "calc.py").write_text(
        "def compute_ratio(a, b):\n"
        "    return a / b\n\n"
        "def label_status(val):\n"
        "    return 'OK' if val > 0 else 'LOW'\n",
        encoding="utf-8",
    )
    _git(["add", "calc.py"], wt_b)
    _git(["commit", "-m", "fix: strict positive label"], wt_b)
    _write_passing_protocol_state(repo, "fix-b", "strict positive label")

    res = _run_mq([
        "land-batch",
        "--workspace-root", str(tmp_path),
        "--repo", repo.name,
        "--task-ids", "fix-a,fix-b",
    ])
    assert res.returncode != 0
    payload = json.loads(res.stdout)
    assert payload["landed_count"] == 1
    assert payload["rejected_count"] == 1
    assert payload["landed"][0]["task_id"] == "fix-a"
    assert payload["rejected"][0]["task_id"] == "fix-b"
    assert payload["rejected"][0]["stage"] == "preflight_checks"
    assert (repo / "tests" / "test_reproduce_fix_a.py").exists()
    assert "val >= 0" in (repo / "calc.py").read_text(encoding="utf-8")


def test_merge_queue_land_batch_and_atomic_revert(tmp_path: Path):
    repo = _init_temp_repo(tmp_path)
    wt_a = _create_worktree(tmp_path, repo, "slice-a")
    wt_b = _create_worktree(tmp_path, repo, "slice-b")

    (wt_a / "feature_a.py").write_text("VALUE_A = 1\n", encoding="utf-8")
    _git(["add", "feature_a.py"], wt_a)
    _git(["commit", "-m", "feat: add A"], wt_a)
    _write_passing_protocol_state(repo, "slice-a", "add slice A", wtype="feature")

    (wt_b / "feature_b.py").write_text("VALUE_B = 2\n", encoding="utf-8")
    _git(["add", "feature_b.py"], wt_b)
    _git(["commit", "-m", "feat: add B"], wt_b)
    _write_passing_protocol_state(repo, "slice-b", "add slice B", wtype="feature")

    res = _run_mq([
        "land-batch",
        "--workspace-root", str(tmp_path),
        "--repo", repo.name,
        "--task-ids", "slice-a,slice-b",
    ])
    assert res.returncode == 0, res.stdout + res.stderr
    payload = json.loads(res.stdout)
    assert payload["landed_count"] == 2
    sha_b = payload["landed"][1]["commit_sha"]
    assert (repo / "feature_a.py").exists()
    assert (repo / "feature_b.py").exists()

    # Revert ONLY slice-b; slice-a stays intact
    rev = _run_mq([
        "revert",
        "--workspace-root", str(tmp_path),
        "--repo", repo.name,
        "--sha", sha_b,
    ])
    assert rev.returncode == 0, rev.stdout + rev.stderr
    assert (repo / "feature_a.py").exists()
    assert not (repo / "feature_b.py").exists()
