"""
gateway/tests/test_reproduce_bug_012_ibkr_watchdog.py
Isolated RED/GREEN reproduction tests for BUG-012:
1. _probe_ibkr_port() must perform an IBKR v100 wire-protocol handshake and return False on EOF
   (e.g., Docker/socat listening while IB Gateway is logged out or awaiting 2FA).
2. _send_watchdog_ntfy() must default to canonical topic 'quant_alerts' instead of 'quant-system-alerts'.
3. GET /api/health must expose IBKR Gateway health snapshot (status, consecutive_failures, last_checked_at).
"""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

GATEWAY_DIR = Path(__file__).resolve().parent.parent
FLEET_ROOT = GATEWAY_DIR.parent.parent
for p in (str(GATEWAY_DIR), str(FLEET_ROOT / "common-lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.engine.ibkr_cache_warmer import (
    IBKRCacheWarmer,
    WATCHDOG_FAILURE_THRESHOLD,
    _probe_ibkr_port,
    _send_watchdog_ntfy,
)


class _FakeSocket:
    def __init__(self, response: bytes):
        self._response = response
        self.sent: list[bytes] = []
        self.timeout: float | None = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def settimeout(self, t: float):
        self.timeout = t

    def sendall(self, data: bytes):
        self.sent.append(data)

    def recv(self, bufsize: int) -> bytes:
        return self._response


def test_probe_ibkr_port_returns_false_on_eof_behind_proxy():
    """TCP connects cleanly (Docker/socat open) but IB Gateway returns 0 bytes (EOF)."""
    fake_sock = _FakeSocket(response=b"")
    with patch("app.engine.ibkr_cache_warmer.socket.create_connection", return_value=fake_sock):
        alive = _probe_ibkr_port("192.168.1.68", 4001)

    assert alive is False, "EOF on IBKR v100 handshake must be treated as offline, not healthy."
    assert fake_sock.sent == [b"API\x00\x00\x00\x00\x09v100..176"]


def test_probe_ibkr_port_returns_true_on_wire_response():
    """Healthy IB Gateway replies with v100 server version bytes."""
    fake_sock = _FakeSocket(response=b"\x00\x00\x00\x1a176\x0020261231 03:00:00 UTC\x00")
    with patch("app.engine.ibkr_cache_warmer.socket.create_connection", return_value=fake_sock):
        alive = _probe_ibkr_port("192.168.1.68", 4001)

    assert alive is True


def test_watchdog_alerts_on_eof_after_threshold():
    """Consecutive EOF responses must trigger the deduplicated outage alert."""
    warmer = IBKRCacheWarmer()
    fake_sock = _FakeSocket(response=b"")
    with patch("app.engine.ibkr_cache_warmer.socket.create_connection", return_value=fake_sock), \
         patch("app.engine.ibkr_cache_warmer._send_watchdog_ntfy", return_value=True) as mock_alert:
        for _ in range(WATCHDOG_FAILURE_THRESHOLD):
            assert warmer.check_ibkr_health(host="192.168.1.68", port=4001) is False

    assert mock_alert.call_count == 1
    assert "Offline" in mock_alert.call_args.kwargs.get("title", "")


def test_send_watchdog_ntfy_defaults_to_quant_alerts_topic():
    """Without NTFY_TOPIC override, watchdog must alert canonical 'quant_alerts' topic."""
    fake_cfg = MagicMock()
    fake_cfg.alerts = None
    env_clean = {k: v for k, v in os.environ.items() if k != "NTFY_TOPIC"}

    with patch.dict(os.environ, env_clean, clear=True), \
         patch("common_lib.config.main_config.load_config", return_value=fake_cfg), \
         patch("common_lib.connectors.alerts.resolve_ntfy_endpoint", return_value="https://ntfy.example.com"), \
         patch("common_lib.connectors.nfty.send_ntfy_notification") as mock_send:
        ok = _send_watchdog_ntfy(title="IBKR Gateway Offline", message="test outage")

    assert ok is True
    assert mock_send.called
    assert mock_send.call_args.kwargs.get("topic") == "quant_alerts", (
        f"Expected canonical topic 'quant_alerts', got {mock_send.call_args.kwargs.get('topic')!r}"
    )


def test_api_health_exposes_ibkr_status_snapshot():
    """GET /api/health must include IBKR watchdog health metadata."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert "ibkr" in body, f"GET /api/health missing 'ibkr' status snapshot: {body}"
    assert {"status", "consecutive_failures", "last_checked_at"}.issubset(body["ibkr"].keys())
