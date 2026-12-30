import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from app.core import quote_feed


COMPOSE_PATH = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def _load_gateway_service():
    data = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    return data["services"]["quant-gateway"]


@pytest.mark.host_only
def test_prod_gateway_does_not_run_uvicorn_reload():
    svc = _load_gateway_service()
    cmd = svc.get("command", [])
    cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
    assert "--reload" not in cmd_str, f"Production quant-gateway must not use --reload: {cmd_str}"


@pytest.mark.host_only
def test_prod_gateway_has_autoheal_label_and_boot_grace():
    svc = _load_gateway_service()
    labels = svc.get("labels") or {}
    if isinstance(labels, list):
        labels = dict(item.split("=", 1) for item in labels if "=" in item)
    assert str(labels.get("autoheal", "")).lower() == "true", f"Expected autoheal=true label, got {labels}"

    start_period = str((svc.get("healthcheck") or {}).get("start_period", "0s")).rstrip("s")
    assert int(start_period) >= 60, f"Expected healthcheck start_period >= 60s, got {start_period}s"


def test_quote_feed_maps_spx_to_gspc():
    quote_feed.clear_quote_cache()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "chart": {
            "result": [
                {
                    "meta": {"regularMarketPrice": 6000.0, "previousClose": 5990.0},
                    "timestamp": [],
                    "indicators": {"quote": [{}]},
                }
            ]
        }
    }
    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp

    result = asyncio.run(quote_feed.fetch_single_quote(mock_client, "SPX"))

    called_url = mock_client.get.call_args[0][0]
    assert "/chart/%5EGSPC" in called_url or "/chart/^GSPC" in called_url, (
        f"Expected SPX to map to ^GSPC for Yahoo Finance, got {called_url}"
    )
    assert result is not None and result["ticker"] == "SPX"
