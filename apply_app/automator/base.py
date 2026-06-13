"""BaseAutomator — shared utilities for all ATS automators."""

import queue
import threading
import time
from typing import Optional


class BaseAutomator:
    def __init__(self, profile: dict, event_queue: queue.Queue):
        self.profile = profile
        self.q = event_queue
        self._continue = threading.Event()
        self._abort = threading.Event()

    # ------------------------------------------------------------------
    # Event helpers — push structured events to the Flask SSE queue
    # ------------------------------------------------------------------

    def log(self, message: str, level: str = "info") -> None:
        self.q.put({"type": "log", "level": level, "message": message})

    def step(self, name: str, message: str) -> None:
        self.q.put({"type": "step", "step": name, "message": message})

    def pause(self, reason: str, hint: str = "") -> bool:
        """Block until user clicks Continue (or Abort). Returns False if aborted."""
        self.q.put({"type": "pause", "reason": reason, "hint": hint})
        self._continue.clear()
        while not self._continue.wait(timeout=1):
            if self._abort.is_set():
                return False
        return True

    def done(self, message: str = "Done") -> None:
        self.q.put({"type": "done", "message": message})

    def error(self, message: str) -> None:
        self.q.put({"type": "error", "message": message})

    def signal_continue(self) -> None:
        self._continue.set()

    def signal_abort(self) -> None:
        self._abort.set()
        self._continue.set()  # unblock any waiting pause

    def is_aborted(self) -> bool:
        return self._abort.is_set()

    # ------------------------------------------------------------------
    # Playwright field-fill helpers
    # ------------------------------------------------------------------

    def try_fill(self, page, selectors: list, value: str, label: str) -> bool:
        """Try each selector in order; fill the first visible input found."""
        if not value:
            return False
        for sel in selectors:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    el.click()
                    el.fill(value)
                    self.log(f"  ✓ {label}")
                    return True
            except Exception:
                continue
        self.log(f"  ⚠ {label} — field not found, skipping", "warn")
        return False

    def try_select_option(self, page, selectors: list, value: str, label: str) -> bool:
        """Try to select a <select> option by label text."""
        if not value:
            return False
        for sel in selectors:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    el.select_option(label=value)
                    self.log(f"  ✓ {label}: {value}")
                    return True
            except Exception:
                # Workday uses custom dropdowns — click and pick by text
                try:
                    el = page.query_selector(sel)
                    if el:
                        el.click()
                        time.sleep(0.4)
                        opt = page.get_by_role("option", name=value, exact=False).first
                        if opt:
                            opt.click()
                            self.log(f"  ✓ {label}: {value}")
                            return True
                except Exception:
                    continue
        self.log(f"  ⚠ {label} — dropdown not found, skipping", "warn")
        return False

    def try_check(self, page, selectors: list, label: str) -> bool:
        """Check a checkbox."""
        for sel in selectors:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    if not el.is_checked():
                        el.check()
                    self.log(f"  ✓ {label} checked")
                    return True
            except Exception:
                continue
        self.log(f"  ⚠ {label} — checkbox not found, skipping", "warn")
        return False

    def try_upload_file(self, page, cv_path: str, label: str = "CV") -> bool:
        """Set a file on any visible file input."""
        import os
        if not os.path.exists(cv_path):
            self.log(f"  ⚠ {label} — file not found at {cv_path}", "warn")
            return False
        try:
            # Hidden inputs need set_input_files directly without visibility check
            inputs = page.query_selector_all('input[type="file"]')
            if inputs:
                inputs[0].set_input_files(cv_path)
                time.sleep(1.5)
                self.log(f"  ✓ {label} uploaded ({os.path.basename(cv_path)})")
                return True
        except Exception as e:
            self.log(f"  ⚠ {label} upload error: {e}", "warn")
        return False

    def click_next(self, page) -> bool:
        """Click the Workday 'Next' navigation button."""
        candidates = [
            '[data-automation-id="bottom-navigation-next-button"]',
            'button[data-automation-id="pageFooter"] >> text=Next',
            'button:has-text("Next")',
            'button:has-text("Save and Continue")',
            'button:has-text("Continue")',
        ]
        for sel in candidates:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible() and btn.is_enabled():
                    btn.click()
                    page.wait_for_load_state("networkidle", timeout=12000)
                    time.sleep(0.5)
                    return True
            except Exception:
                continue
        return False
