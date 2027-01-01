import json
import subprocess
import sys
from pathlib import Path


def test_dry_run_demo_passes():
    pkg_root = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        [sys.executable, "-m", "nursing_care.sim.dry_run_demo",
         "--config-dir", str(pkg_root / "config")],
        cwd=str(pkg_root), capture_output=True, text=True, timeout=60,
    )
    assert out.returncode == 0, out.stderr + out.stdout
    report = json.loads(out.stdout)
    assert report["passed"] is True
    assert all(a["passed"] for a in report["acts"].values())
