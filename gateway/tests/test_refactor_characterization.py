import ast
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

GATEWAY_ROOT = Path(__file__).resolve().parents[1]
if str(GATEWAY_ROOT) not in sys.path:
    sys.path.insert(0, str(GATEWAY_ROOT))


ALL_PACKAGE_MODULES = [
    # engine/gexdex package
    GATEWAY_ROOT / "app" / "engine" / "gexdex" / "__init__.py",
    GATEWAY_ROOT / "app" / "engine" / "gexdex" / "schemas.py",
    GATEWAY_ROOT / "app" / "engine" / "gexdex" / "chain_cache.py",
    GATEWAY_ROOT / "app" / "engine" / "gexdex" / "ibkr_provider.py",
    GATEWAY_ROOT / "app" / "engine" / "gexdex" / "tradingedge_provider.py",
    GATEWAY_ROOT / "app" / "engine" / "gexdex" / "facade.py",
    # engine shims
    GATEWAY_ROOT / "app" / "engine" / "models.py",
    GATEWAY_ROOT / "app" / "engine" / "service.py",
    # quant_levels package
    GATEWAY_ROOT / "app" / "quant_levels" / "__init__.py",
    GATEWAY_ROOT / "app" / "quant_levels" / "schemas.py",
    GATEWAY_ROOT / "app" / "quant_levels" / "schedule.py",
    GATEWAY_ROOT / "app" / "quant_levels" / "macro_correlation.py",
    GATEWAY_ROOT / "app" / "quant_levels" / "move_conviction.py",
    GATEWAY_ROOT / "app" / "quant_levels" / "candles_repository.py",
    GATEWAY_ROOT / "app" / "quant_levels" / "router.py",
    # quant_levels shims
    GATEWAY_ROOT / "app" / "core" / "quant_levels_models.py",
    GATEWAY_ROOT / "app" / "routers" / "quant_levels_status.py",
]


def test_all_domain_modules_and_shims_parse_cleanly():
    for path in ALL_PACKAGE_MODULES:
        assert path.exists(), f"Missing expected module: {path}"
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _internal_imports(path: Path, pkg_prefix: str) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    deps: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(pkg_prefix):
            deps.add(node.module)
    return deps


def test_zero_circular_imports_within_packages():
    for pkg_dir, prefix in (
        (GATEWAY_ROOT / "app" / "engine" / "gexdex", "app.engine.gexdex."),
        (GATEWAY_ROOT / "app" / "quant_levels", "app.quant_levels."),
    ):
        graph = {}
        for py in pkg_dir.glob("*.py"):
            if py.name == "__init__.py":
                continue
            mod_name = f"{prefix}{py.stem}"
            graph[mod_name] = {d for d in _internal_imports(py, prefix) if d in set()}
        # Build full module set first
        mods = {f"{prefix}{py.stem}" for py in pkg_dir.glob("*.py") if py.name != "__init__.py"}
        for py in pkg_dir.glob("*.py"):
            if py.name == "__init__.py":
                continue
            mod_name = f"{prefix}{py.stem}"
            graph[mod_name] = {d for d in _internal_imports(py, prefix) if d in mods}

        visiting: set[str] = set()
        visited: set[str] = set()

        def dfs(node: str) -> None:
            assert node not in visiting, f"Circular import detected involving {node}"
            if node in visited:
                return
            visiting.add(node)
            for dep in graph.get(node, ()):
                dfs(dep)
            visiting.remove(node)
            visited.add(node)

        for m in mods:
            dfs(m)


def test_quant_levels_schedule_pure_behavior():
    from app.quant_levels.schedule import get_expected_quant_levels_date, pd_not_na

    et = ZoneInfo("America/New_York")
    # Monday before 6:30 ET -> previous Friday
    assert get_expected_quant_levels_date(datetime(2026, 12, 21, 6, 0, tzinfo=et)).isoformat() == "2026-12-18"
    # Monday at/after 6:30 ET -> Monday
    assert get_expected_quant_levels_date(datetime(2026, 12, 21, 6, 30, tzinfo=et)).isoformat() == "2026-12-21"
    # Saturday -> Friday
    assert get_expected_quant_levels_date(datetime(2026, 12, 19, 12, 0, tzinfo=et)).isoformat() == "2026-12-18"
    # Sunday -> Friday
    assert get_expected_quant_levels_date(datetime(2026, 12, 20, 12, 0, tzinfo=et)).isoformat() == "2026-12-18"

    assert pd_not_na("6000") is True
    assert pd_not_na(None) is False
    assert pd_not_na("NaN") is False
    assert pd_not_na("") is False


def test_engine_models_shim_parity():
    pytest.importorskip("pydantic")
    from app.engine import models as legacy_models
    from app.engine.gexdex import schemas as new_schemas

    assert legacy_models.GexDexTickerMetrics is new_schemas.GexDexTickerMetrics
    assert legacy_models.StrikeDetail is new_schemas.StrikeDetail
    assert legacy_models.StrikeDistributionResponse is new_schemas.StrikeDistributionResponse


def test_quant_levels_models_shim_parity():
    pytest.importorskip("pydantic")
    from app.core import quant_levels_models as legacy_models
    from app.quant_levels import schemas as new_schemas

    assert legacy_models.QuantLevelDataResponse is new_schemas.QuantLevelDataResponse
    assert legacy_models.MoveConvictionContext is new_schemas.MoveConvictionContext
    assert legacy_models.CandlestickBar is new_schemas.CandlestickBar
