"""
REPRODUCTION TEST (BUG-013):
Stage 1.5 self-hosted runner deadlock in quant-pwa/.github/workflows/deploy.yml.

When quant-pwa master runs on the single self-hosted Synology NAS runner and executes
`gh run watch` waiting on a queued common-lib run, common-lib can never start because
quant-pwa is holding the only runner. Topological push ordering is enforced upstream
by scripts/push_fleet.py.
"""

from pathlib import Path
import pytest


DEPLOY_YML = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "deploy.yml"


@pytest.mark.host_only
def test_reproduce_bug_013_no_stage_1_5_runner_deadlock():
    content = DEPLOY_YML.read_text(encoding="utf-8")

    assert "Stage 1.5: Upstream Fleet Synchronization Gate" not in content, (
        "deploy.yml must not include Stage 1.5 upstream wait step on the single self-hosted runner"
    )
    assert "gh run watch" not in content, (
        "deploy.yml must not block the self-hosted runner with `gh run watch` (BUG-013 deadlock)"
    )
