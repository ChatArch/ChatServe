"""Read-only ChatServe pages for a trusted Glance host."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

from chatlogin.fastapi import FastAPIAuth
from fastapi import FastAPI

from .config import read_config
from .fleet import Fleet
from .web import _site


def operator_for(home: Path) -> str:
    """Resolve the single shared operator. The host must also require Role.ADMIN."""
    return read_config(home, require_glance=True)["username"]


def _management_url(origin: str, origins: list[str]) -> str:
    """Select only a configured HTTPS sibling in the same environment."""
    domain = (urlsplit(origin).hostname or "").partition(".")[2]
    matches = [
        candidate for candidate in origins
        if re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", candidate)
        and domain and urlsplit(candidate).hostname.partition(".")[2] == domain
        and candidate != origin
    ]
    return matches[0] + "/" if len(matches) == 1 else ""


def create_module(*, home: Path, auth: FastAPIAuth, sidebar_html: str = "") -> FastAPI:
    """Mount at /server. Provide only trusted, server-rendered sidebar markup."""
    config = read_config(home, require_glance=True)
    return _site(
        auth, Fleet.load(home, read_only=True), home,
        operator=config["username"], management=_management_url(auth.origin, config["origins"]),
        sidebar_html=sidebar_html,
    )
