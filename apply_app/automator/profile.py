"""Loads the apply_profile.yaml and exposes it as a plain dict."""

import os
import yaml

_PROFILE_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "config", "apply_profile.yaml"
)


def load_profile() -> dict:
    with open(_PROFILE_PATH, "r") as f:
        return yaml.safe_load(f)


def cv_abs_path(profile: dict) -> str:
    """Resolve CV path relative to repo root."""
    raw = profile.get("cv", {}).get("path", "./data/cv.pdf")
    repo_root = os.path.join(os.path.dirname(__file__), "..", "..")
    return os.path.abspath(os.path.join(repo_root, raw))
