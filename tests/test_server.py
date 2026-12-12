"""Backend HTTP API (used by the Electron plugin)."""
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from autoedit.server import App, make_handler


@pytest.fixture(scope="module")
def server():
    app = App()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app, "secret"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def call(base, method, path, body=None, token="secret"):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"X-AutoEdit-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_token_required(server):
    assert call(server, "GET", "/api/ping", token="wrong")[0] == 403
    assert call(server, "GET", "/api/ping")[1]["ok"]


def test_profiles_and_settings(server):
    code, profs = call(server, "GET", "/api/profiles")
    ids = {p["id"] for p in profs}
    assert {"cinematic_drone", "instagram_reel", "interview_ch", "youtube", "yt_travel", "reel_podcast"} <= ids
    code, rules = call(server, "GET", "/api/profiles/instagram_reel")
    assert rules["width"] == 1080 and rules["height"] == 1920
    rules["label"] = "Mein Reel"
    assert call(server, "POST", "/api/profiles", {"id": "mein_reel", "rules": rules})[0] == 200
    assert any(p["id"] == "mein_reel" and not p["builtin"] for p in call(server, "GET", "/api/profiles")[1])
    assert call(server, "DELETE", "/api/profiles/mein_reel")[1]["deleted"]
    code, s = call(server, "POST", "/api/settings", {"duck_db": -12})
    assert s["duck_db"] == -12


def test_resolve_errors_are_explained(server):
    code, body = call(server, "GET", "/api/project")
    assert code == 400 and body["error"]["hint"]


def test_instruction_endpoint(server):
    code, r = call(server, "POST", "/api/instruction", {"text": "drei Reels mit Untertiteln"})
    assert r["clip_count"] == 3 and r["subtitles"]


def test_job_flow_and_errors(server, media):
    code, job = call(server, "POST", "/api/analyze", {"files": [str(media["pan_r"])]})
    for _ in range(120):
        code, j = call(server, "GET", f"/api/jobs/{job['id']}")
        if j["status"] != "running":
            break
        time.sleep(0.5)
    assert j["status"] == "done" and j["result"][0]["shots"]
    code, job = call(server, "POST", "/api/jobs", {"files": ["/does/not/exist.mp4"], "profile": "auto_cut"})
    for _ in range(40):
        code, j = call(server, "GET", f"/api/jobs/{job['id']}")
        if j["status"] != "running":
            break
        time.sleep(0.25)
    assert j["status"] == "error" and j["error"]["code"] == "media_missing" and j["error"]["hint"]
    code, body = call(server, "POST", "/api/jobs", {"files": []})
    assert code == 400


def test_music_analyze_endpoint(server, media):
    code, ma = call(server, "POST", "/api/music/analyze", {"path": str(media["music120"])})
    assert code == 200 and abs(ma["bpm"] - 120) < 2.5 and ma["beats"]
