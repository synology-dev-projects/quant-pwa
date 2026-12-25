import json
import sys
from pathlib import Path

GATEWAY_ROOT = Path(__file__).resolve().parents[1]
if str(GATEWAY_ROOT) not in sys.path:
    sys.path.insert(0, str(GATEWAY_ROOT))

from app import config as config_module


def test_load_version_metadata_resolves_docker_layout(tmp_path):
    """
    Reproduces Docker layout where config.py lives at /app/app/config.py
    and version.json is mounted at /app/version.json (parents[1], not parents[2]).
    """
    app_root = tmp_path / "app"
    inner_app = app_root / "app"
    inner_app.mkdir(parents=True)
    fake_config_file = inner_app / "config.py"
    fake_config_file.write_text("# fake", encoding="utf-8")

    expected = {"version": "v1.3.5", "build": "2026-12-25-abc1234"}
    (app_root / "version.json").write_text(json.dumps(expected), encoding="utf-8")

    meta = config_module._load_version_metadata(base_file=fake_config_file)
    assert meta.get("version") == "v1.3.5"
    assert meta.get("build") == "2026-12-25-abc1234"
