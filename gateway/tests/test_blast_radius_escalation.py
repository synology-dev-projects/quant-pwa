import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

pytestmark = pytest.mark.host_only

_parents = Path(__file__).resolve().parents
if len(_parents) <= 2 or not (_parents[2] / "scripts" / "protocol_graph.py").exists():
    pytest.skip("scripts/protocol_graph.py not present in container environment", allow_module_level=True)

PWA_ROOT = _parents[2]
SCRIPT = PWA_ROOT / "scripts" / "protocol_graph.py"
sys.path.insert(0, str(PWA_ROOT / "scripts"))

import protocol_graph as pg  # noqa: E402


def _run_cli(task_id: str, *args: str, env_extra: dict | None = None):
    env = os.environ.copy()
    env["PROTOCOL_TEST_MODE"] = "1"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--task", task_id, *args],
        cwd=str(PWA_ROOT),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _read_state(task_id: str) -> dict:
    return json.loads((PWA_ROOT / ".protocol_states" / f"{task_id}.json").read_text(encoding="utf-8"))


def _cleanup(task_id: str):
    state_path = PWA_ROOT / ".protocol_states" / f"{task_id}.json"
    if state_path.exists():
        state_path.unlink()


def test_normal_files_stay_tier_s():
    eff, triggers, checks = pg.evaluate_blast_radius_escalation(
        ["frontend/src/tabs/watchlist_view.js", "docs/README.md"], "S"
    )
    assert eff == "S"
    assert triggers == []
    assert checks == []


def test_auth_diff_escalates_s_to_m():
    eff, triggers, checks = pg.evaluate_blast_radius_escalation(
        ["gateway/app/core/auth.py"], "S"
    )
    assert eff == "M"
    assert any(t["category"] == "auth" and t["min_tier"] == "M" for t in triggers)
    assert any("compare_digest" in c for c in checks)


def test_infra_diff_escalates_s_to_m_with_ram_check():
    eff, triggers, checks = pg.evaluate_blast_radius_escalation(
        ["docker-compose.yml", "gateway/Dockerfile"], "S"
    )
    assert eff == "M"
    assert len(triggers) == 2
    assert any("350MB" in c for c in checks)


def test_database_diff_escalates_s_and_m_to_l():
    for req in ("S", "M"):
        eff, triggers, checks = pg.evaluate_blast_radius_escalation(
            ["common_lib/database/pool.py"], req
        )
        assert eff == "L"
        assert any(t["category"] == "database" and t["min_tier"] == "L" for t in triggers)
        assert any("Connection-pool" in c for c in checks)
        assert any("350MB" in c for c in checks)


def test_postgres_connector_windows_path_escalates_to_l():
    eff, _, _ = pg.evaluate_blast_radius_escalation(
        [r"common_lib\connectors\postgres.py"], "S"
    )
    assert eff == "L"


def test_tier_l_never_downgrades():
    eff, triggers, _ = pg.evaluate_blast_radius_escalation(
        ["gateway/app/core/auth.py"], "L"
    )
    assert eff == "L"
    assert len(triggers) == 1


def test_cli_plan_approve_and_audit_auto_escalate():
    task_id = "TEST-ESC-005"
    _cleanup(task_id)
    try:
        res = _run_cli(task_id, "start", "--type", "feature", "--name", "test-escalation")
        assert res.returncode == 0, res.stderr

        # Escalate S -> M at plan-approve via --files
        res = _run_cli(task_id, "plan-approve", "--tier", "S", "--files", "docker-compose.yml")
        assert res.returncode == 0, res.stderr
        assert "Tier S -> Tier M" in res.stdout
        state = _read_state(task_id)
        assert state["execution_tier"] == "M"
        assert any(e["event"] == "BLAST_RADIUS_ESCALATED" for e in state["audit_trail"])

        # Escalate M -> L at audit when diff introduces database connector change
        res = _run_cli(
            task_id,
            "audit",
            env_extra={"PROTOCOL_TEST_AUDIT_DIFF": "common_lib/connectors/postgres.py"},
        )
        assert res.returncode == 0, res.stderr
        assert "Tier M -> Tier L" in res.stdout
        state = _read_state(task_id)
        assert state["execution_tier"] == "L"
        assert any("Connection-pool" in c for c in state.get("required_safety_checks", []))
    finally:
        _cleanup(task_id)
