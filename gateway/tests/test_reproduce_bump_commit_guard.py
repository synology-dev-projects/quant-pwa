"""
Reproduction test for silent auto-bump commit failures during promote-prod and
broken Windows `python3` Store alias resolution in generated pre-commit hooks.
"""

import importlib.util
from pathlib import Path
import pytest


def _find_fleet_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "scripts" / "install_all_hooks.py").exists():
            return parent
    pytest.skip("Host fleet scripts not mounted in container")


@pytest.mark.host_only
def test_reproduce_pre_commit_hook_does_not_use_broken_command_v_python3():
    fleet_root = _find_fleet_root()
    spec = importlib.util.spec_from_file_location("install_all_hooks", fleet_root / "scripts" / "install_all_hooks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    pwa_hook = mod.generate_pre_commit_script("quant-pwa", fleet_root / "quant-pwa")
    common_hook = mod.generate_pre_commit_script("common-lib", fleet_root / "common-lib")

    # On Windows, `command -v python3` returns the broken Microsoft Store stub!
    assert "PY_BIN=$(command -v python3 || command -v python)" not in pwa_hook, (
        "quant-pwa pre-commit hook must probe a working python binary (--version), not raw `command -v python3`."
    )
    assert "PY_BIN=$(command -v python3 || command -v python)" not in common_hook, (
        "common-lib pre-commit hook must probe a working python binary (--version), not raw `command -v python3`."
    )


@pytest.mark.host_only
def test_reproduce_promote_prod_checks_auto_bump_commit_exit_code():
    fleet_root = _find_fleet_root()
    pg_src = (fleet_root / "quant-pwa" / "scripts" / "protocol_graph.py").read_text(encoding="utf-8")
    # Ensure auto-bump commit checks returncode and aborts on failure instead of silently shipping stale version
    assert "commit_res = subprocess.run" in pg_src and "commit_res.returncode != 0" in pg_src, (
        "protocol_graph.py promote-prod must check git commit returncode and abort on failure."
    )
