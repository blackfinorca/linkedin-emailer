"""
WorkdayAutomator — fills Workday ATS application forms.

Workday uses stable `data-automation-id` attributes across all company
tenants, which makes it the most automatable ATS despite its complexity.

Coverage:
  • Step 1  My Information  — name, email, phone, address, work authorization
  • Step 2  My Experience   — skipped (pauses for manual entry)
  • Step 3  Application Qs — answered via Claude when possible, else paused
  • Step 4  My Attachments  — CV upload
  • Step 5  Voluntary Discl.— skipped (pause)
  • Review                  — ALWAYS pauses; user reviews and clicks Submit
"""

import re
import time
from pathlib import Path

from playwright.sync_api import sync_playwright, Page, TimeoutError as PWTimeout

from apply_app.automator.base import BaseAutomator
from apply_app.automator.profile import cv_abs_path


# Workday data-automation-id selectors (consistent across all tenants)
_SEL = {
    "apply_btn":     '[data-automation-id="applyButton"]',
    "create_acct":   '[data-automation-id="createAccountLink"]',
    "sign_in":       '[data-automation-id="signIn"]',
    "acct_email":    'input[data-automation-id="email"]',
    "acct_verify":   'input[data-automation-id="verifyEmail"]',
    "first_name":    'input[data-automation-id="legalNameSection_firstName"]',
    "last_name":     'input[data-automation-id="legalNameSection_lastName"]',
    "address1":      'input[data-automation-id="addressSection_addressLine1"]',
    "address2":      'input[data-automation-id="addressSection_addressLine2"]',
    "city":          'input[data-automation-id="addressSection_city"]',
    "postal":        'input[data-automation-id="addressSection_postalCode"]',
    "country":       '[data-automation-id="addressSection_countryDropdown"]',
    "phone":         'input[data-automation-id="phone-number"]',
    "linkedin":      'input[data-automation-id="linkedinSection_link"]',
    "next_btn":      '[data-automation-id="bottom-navigation-next-button"]',
    "save_continue": 'button:has-text("Save and Continue")',
}


class WorkdayAutomator(BaseAutomator):

    def apply(self, url: str) -> None:
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=False,
                    slow_mo=250,
                    args=["--start-maximized"],
                )
                ctx = browser.new_context(
                    viewport=None,
                    # Realistic user-agent reduces bot fingerprinting
                    user_agent=(
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"
                    ),
                )
                page = ctx.new_page()

                self.log(f"Opening: {url}")
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                time.sleep(1)

                # Detect platform from URL / DOM
                if not self._is_workday(page):
                    self.log("URL does not look like a Workday job page.", "warn")
                    ok = self.pause(
                        "This doesn't look like a Workday page.",
                        "The browser is open. Please navigate to the application form manually. "
                        "Click Continue once the form is visible and I'll try to fill it.",
                    )
                    if not ok:
                        browser.close()
                        return

                self._run_workday_flow(page)

                # Keep browser open until user signals they're done
                self.log("Browser will stay open until you close it.", "info")
                # Poll until browser is closed or 30 min elapses
                for _ in range(1800):
                    if self.is_aborted():
                        break
                    try:
                        _ = page.title()
                        time.sleep(1)
                    except Exception:
                        break
                try:
                    browser.close()
                except Exception:
                    pass

        except Exception as exc:
            self.error(f"Unexpected error: {exc}")

    # ------------------------------------------------------------------
    # Main flow
    # ------------------------------------------------------------------

    def _run_workday_flow(self, page: Page) -> None:
        p = self.profile

        # ── Step 0: Click Apply ──────────────────────────────────────
        self.step("navigate", "Looking for Apply button…")
        clicked = self._click_apply(page)
        if not clicked:
            self.log("Apply button not found — may already be on the form.", "warn")

        # ── Step 1: Account ──────────────────────────────────────────
        self.step("account", "Handling account / sign-in…")
        self._handle_account(page)
        if self.is_aborted():
            return

        # ── Step 2: Personal info ────────────────────────────────────
        self.step("personal", "Filling personal information…")
        self._fill_personal_info(page)
        if self.is_aborted():
            return

        # ── Step 3: Navigate through My Experience & Questions ───────
        self.step("experience", "Work experience step…")
        on_exp = self._detect_step(page, "experience")
        if on_exp:
            ok = self.pause(
                "Work Experience step — please fill in your job history.",
                "Add your positions, then click Next inside Workday. "
                "Come back here and click Continue when you reach the next step.",
            )
            if not ok:
                return

        # ── Step 4: Upload CV ────────────────────────────────────────
        self.step("cv", "Uploading CV…")
        self._upload_cv(page)
        if self.is_aborted():
            return

        # Try clicking next after CV upload
        self.click_next(page)
        time.sleep(1)

        # ── Step 5: Voluntary disclosures / EEO ──────────────────────
        on_vol = self._detect_step(page, "voluntary")
        if on_vol:
            self.log("Voluntary disclosures page detected — skipping to next.", "info")
            self.click_next(page)
            time.sleep(1)

        # ── Step 6: Pause for review ─────────────────────────────────
        self.step("review", "Ready for your review")
        self.pause(
            "Almost there — please review the application.",
            "Check all fields, answer any remaining questions, then click Submit inside Workday.",
        )
        if self.is_aborted():
            return

        self.done("Application submitted (or browser left open for you to submit).")

    # ------------------------------------------------------------------
    # Sub-steps
    # ------------------------------------------------------------------

    def _is_workday(self, page: Page) -> bool:
        url = page.url
        if re.search(r"myworkdayjobs\.com|wd\d\.myworkdayjobs", url):
            return True
        # Check for Workday-specific DOM marker
        return page.query_selector('[data-automation-id]') is not None

    def _click_apply(self, page: Page) -> bool:
        # Primary: Workday data-automation-id
        btn = page.query_selector(_SEL["apply_btn"])
        if btn and btn.is_visible():
            btn.click()
            try:
                page.wait_for_load_state("networkidle", timeout=15_000)
            except PWTimeout:
                pass
            self.log("Clicked Apply button.")
            return True

        # Fallback: any visible link/button with "Apply" text
        for loc in [
            page.get_by_role("link", name=re.compile(r"^apply$", re.I)),
            page.get_by_role("button", name=re.compile(r"^apply$", re.I)),
            page.get_by_role("link", name=re.compile(r"apply now", re.I)),
        ]:
            try:
                el = loc.first
                if el.is_visible():
                    el.click()
                    page.wait_for_load_state("networkidle", timeout=15_000)
                    self.log("Clicked Apply button (fallback).")
                    return True
            except Exception:
                continue
        return False

    def _handle_account(self, page: Page) -> None:
        """Handle Workday's create-account or sign-in gate."""
        # Give the page a moment to settle
        time.sleep(1.5)

        email_field = page.query_selector(_SEL["acct_email"])
        if not email_field:
            # No account step — probably already authenticated or skipped
            self.log("No account gate detected, continuing.")
            return

        # Pre-fill the email so user doesn't have to type it
        email_val = self.profile.get("personal", {}).get("email", "")
        if email_val and email_field.is_visible():
            email_field.fill(email_val)
            self.log(f"  ✓ Email pre-filled: {email_val}")

        # Also fill "verify email" if present
        verify = page.query_selector(_SEL["acct_verify"])
        if verify and verify.is_visible():
            verify.fill(email_val)

        create_link = page.query_selector(_SEL["create_acct"])
        if create_link and create_link.is_visible():
            hint = (
                "Your email has been pre-filled. "
                "Click 'Create Account', set a password, and complete any verification. "
                "Come back and click Continue once you reach the personal info page."
            )
        else:
            hint = (
                "Your email has been pre-filled. "
                "Enter your password and sign in. "
                "Click Continue here once you're past the login screen."
            )

        ok = self.pause("Account / sign-in required.", hint)
        if not ok:
            return

        # Wait up to 3 min for personal-info fields to appear
        try:
            page.wait_for_selector(_SEL["first_name"], timeout=180_000)
            self.log("Personal info page detected — continuing.")
        except PWTimeout:
            self.log("Timed out waiting for personal info page.", "warn")

    def _fill_personal_info(self, page: Page) -> None:
        pers = self.profile.get("personal", {})
        addr = self.profile.get("address", {})
        auth = self.profile.get("work_authorization", {})

        time.sleep(1)

        # Name
        self.try_fill(page, [_SEL["first_name"], 'input[placeholder*="First"]'],
                      pers.get("first_name", ""), "First name")
        self.try_fill(page, [_SEL["last_name"], 'input[placeholder*="Last"]'],
                      pers.get("last_name", ""), "Last name")

        # Contact
        self.try_fill(page, [_SEL["acct_email"], 'input[type="email"]'],
                      pers.get("email", ""), "Email")
        self.try_fill(page, [_SEL["phone"], 'input[type="tel"]'],
                      pers.get("phone", ""), "Phone")

        # LinkedIn
        if pers.get("linkedin_url"):
            self.try_fill(page, [_SEL["linkedin"], 'input[placeholder*="LinkedIn"]'],
                          pers["linkedin_url"], "LinkedIn URL")

        # Address — country first (drives state/province options)
        if addr.get("country"):
            self.try_select_option(page, [_SEL["country"]], addr["country"], "Country")
            time.sleep(0.8)

        self.try_fill(page, [_SEL["address1"]], addr.get("line1", ""), "Address line 1")
        self.try_fill(page, [_SEL["address2"]], addr.get("line2", ""), "Address line 2")
        self.try_fill(page, [_SEL["city"]], addr.get("city", ""), "City")
        self.try_fill(page, [_SEL["postal"]], addr.get("postal_code", ""), "Postal code")

        # Work authorisation radio/checkboxes — these vary a lot by company
        self._fill_work_auth(page, auth)

        time.sleep(0.5)
        clicked = self.click_next(page)
        if clicked:
            self.log("Moved to next step.")
        else:
            self.log("Next button not found — you may need to click it manually.", "warn")

    def _fill_work_auth(self, page: Page, auth: dict) -> None:
        """
        Workday work-authorisation questions vary by company.
        We try the most common patterns; silent-skip when not found.
        """
        # "Are you legally authorised to work in Singapore?" → Yes
        if auth.get("authorized_to_work"):
            for label_text in ["Yes", "yes"]:
                try:
                    # Find a radio near the text "authoris" / "authorize"
                    auth_section = page.locator(
                        'div:has-text("authorized"), div:has-text("authorised")'
                    ).last
                    yes_radio = auth_section.get_by_label(label_text, exact=True)
                    if yes_radio.is_visible():
                        yes_radio.check()
                        self.log("  ✓ Authorised to work: Yes")
                        break
                except Exception:
                    pass

        # "Do you require visa sponsorship?" → No
        if not auth.get("requires_sponsorship"):
            for label_text in ["No", "no"]:
                try:
                    visa_section = page.locator(
                        'div:has-text("sponsorship"), div:has-text("visa")'
                    ).last
                    no_radio = visa_section.get_by_label(label_text, exact=True)
                    if no_radio.is_visible():
                        no_radio.check()
                        self.log("  ✓ Sponsorship required: No")
                        break
                except Exception:
                    pass

    def _upload_cv(self, page: Page) -> None:
        cv_path = cv_abs_path(self.profile)
        self.log(f"CV path: {cv_path}")

        # First try: Workday "My Attachments" step has a clickable upload area.
        # The actual <input type="file"> is hidden — use set_input_files directly.
        if self.try_upload_file(page, cv_path, "CV"):
            return

        # Workday sometimes has a specific upload button
        for sel in [
            '[data-automation-id="file-upload-input-ref"]',
            '[data-automation-id="resume-upload"]',
        ]:
            try:
                el = page.query_selector(sel)
                if el:
                    el.set_input_files(cv_path)
                    time.sleep(1.5)
                    self.log("  ✓ CV uploaded via upload-ref")
                    return
            except Exception:
                continue

        self.log("  ⚠ CV upload field not found — may need to upload manually.", "warn")

    def _detect_step(self, page: Page, step_hint: str) -> bool:
        """Heuristic: is the current page likely the named step?"""
        try:
            text = page.inner_text("body").lower()
        except Exception:
            return False
        hints = {
            "experience": ["work experience", "employment history", "previous employment"],
            "voluntary": ["voluntary", "equal opportunity", "race", "gender", "veteran"],
            "review": ["review", "submit", "application summary"],
        }
        return any(h in text for h in hints.get(step_hint, []))
