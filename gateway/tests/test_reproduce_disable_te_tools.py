import ast
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

GATEWAY_ROOT = Path(__file__).resolve().parents[1]
if str(GATEWAY_ROOT) not in sys.path:
    sys.path.insert(0, str(GATEWAY_ROOT))

from app.engine import service
from app.engine.gexdex import tradingedge_provider


def test_get_shared_session_never_calls_tradingedge_login():
    """get_shared_session must be disabled and never hit tools.tradingedge.club/login."""
    service._SHARED_SESSION = None
    mock_cfg = MagicMock()
    with patch.object(tradingedge_provider, "get_shared_config", return_value=mock_cfg), \
         patch.object(tradingedge_provider, "get_authenticated_session") as mock_auth:
        res = service.get_shared_session(force_refresh=True)
        assert res is None
        mock_auth.assert_not_called()


def test_fetch_raw_data_never_calls_tradingedge_tools():
    """fetch_raw_data_for_ticker must return None without calling tools.tradingedge.club."""
    service._SHARED_SESSION = None
    service._RAW_CACHE.clear()
    mock_cfg = MagicMock()
    with patch.object(tradingedge_provider, "get_shared_config", return_value=mock_cfg), \
         patch.object(tradingedge_provider, "get_authenticated_session") as mock_auth, \
         patch.object(tradingedge_provider, "extract_raw_data") as mock_extract:
        res = service.fetch_raw_data_for_ticker("SPX", force_refresh=True)
        assert res is None
        mock_auth.assert_not_called()
        mock_extract.assert_not_called()


def test_fetch_spx_gex_sync_never_calls_tradingedge():
    """Quant levels polling must not call get_strike_distribution / tools.tradingedge.club."""
    try:
        from app.routers import quant_levels_status
        with patch("app.engine.service.get_strike_distribution") as mock_dist:
            res = quant_levels_status._fetch_spx_gex_sync()
            assert res == {}
            mock_dist.assert_not_called()
    except ModuleNotFoundError:
        src = (GATEWAY_ROOT / "app" / "routers" / "quant_levels_status.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_fetch_spx_gex_sync")
        fn_src = ast.get_source_segment(src, fn) or ""
        assert "get_strike_distribution" not in fn_src
