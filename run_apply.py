"""
Entry point for the Job Application Automator.

Usage:
    python run_apply.py

Then open http://localhost:5001 in your browser.
"""

import os
import sys
import webbrowser
import threading

# Ensure imports work from repo root
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from apply_app.app import app


def _open_browser():
    import time
    time.sleep(1)
    webbrowser.open("http://localhost:5001")


if __name__ == "__main__":
    print("=" * 50)
    print("  Job Application Automator")
    print("  http://localhost:5001")
    print("  Press Ctrl+C to stop")
    print("=" * 50)

    # Auto-open browser after a short delay
    t = threading.Thread(target=_open_browser, daemon=True)
    t.start()

    app.run(
        host="127.0.0.1",
        port=5001,
        debug=False,
        threaded=True,
        use_reloader=False,
    )
