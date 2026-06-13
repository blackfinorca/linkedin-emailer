"""
Flask web app — Job Application Automator control panel.

Single-user local app.  One automation job at a time.
Run with:  python run_apply.py
"""

import json
import queue
import threading
from flask import Flask, Response, jsonify, render_template, request

from apply_app.automator.profile import load_profile
from apply_app.automator.workday import WorkdayAutomator

app = Flask(__name__)

# Global state — single-user, single job at a time
_event_queue: queue.Queue = queue.Queue()
_automator: WorkdayAutomator | None = None
_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    profile = load_profile()
    return render_template("index.html", profile=profile)


@app.route("/start", methods=["POST"])
def start():
    global _automator, _event_queue

    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "url is required"}), 400
    if not url.startswith("http"):
        return jsonify({"error": "url must start with http"}), 400

    with _lock:
        # Stop any running automator
        if _automator is not None:
            _automator.signal_abort()

        _event_queue = queue.Queue()
        profile = load_profile()
        _automator = WorkdayAutomator(profile, _event_queue)

    def _run():
        _automator.apply(url)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return jsonify({"status": "started"})


@app.route("/continue", methods=["POST"])
def continue_flow():
    with _lock:
        if _automator is not None:
            _automator.signal_continue()
    return jsonify({"status": "continued"})


@app.route("/abort", methods=["POST"])
def abort_flow():
    with _lock:
        if _automator is not None:
            _automator.signal_abort()
    return jsonify({"status": "aborted"})


@app.route("/events")
def events():
    """Server-Sent Events stream — pushes automation progress to the browser."""

    def generate():
        # Yield a comment to open the connection immediately
        yield ": connected\n\n"
        while True:
            try:
                evt = _event_queue.get(timeout=20)
                yield f"data: {json.dumps(evt)}\n\n"
                if evt.get("type") in ("done", "error"):
                    break
            except queue.Empty:
                # Keep-alive ping so the connection doesn't time out
                yield ": ping\n\n"

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
