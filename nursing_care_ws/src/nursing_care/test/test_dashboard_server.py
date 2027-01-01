import json
import threading
import urllib.request

from nursing_care.core.dashboard_server import DashboardHTTPServer
from nursing_care.core.dashboard_state import DashboardState


def _get(url):
    with urllib.request.urlopen(url, timeout=3) as resp:
        return resp.status, resp.read().decode("utf-8")


def _post(url, body):
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_server_roundtrip(tmp_path):
    html = tmp_path / "index.html"
    html.write_text("<html>dashboard</html>", encoding="utf-8")
    state = DashboardState([{"id": "elder_li", "name": "李爷爷", "device_id": "BAND-LI-001"}])
    state.update_band({"device_id": "BAND-LI-001", "heart_rate": 72, "spo2": 97,
                       "battery": 86, "online": True, "ts": 1.0})
    calls = []
    server = DashboardHTTPServer(
        state, str(html), lambda path, body: (calls.append((path, body)) or {"ok": True}),
        host="127.0.0.1", port=0,
    )
    port = server.start()
    try:
        status, body = _get(f"http://127.0.0.1:{port}/")
        assert status == 200 and "dashboard" in body

        status, body = _get(f"http://127.0.0.1:{port}/api/state")
        st = json.loads(body)
        assert st["elders"][0]["heart_rate"] == 72

        status, resp = _post(f"http://127.0.0.1:{port}/api/task", {"action": "start_patrol"})
        assert status == 200 and resp["ok"]
        assert calls[-1] == ("/api/task", {"action": "start_patrol"})
    finally:
        server.stop()
