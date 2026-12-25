"""Settings, read from environment variables or a .env file."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit


class ConfigError(Exception):
    """A setting is missing or not usable."""


@dataclass(frozen=True)
class Config:
    site: str
    email: str
    api_token: str
    project: str
    space: str
    product: str
    internal_labels: frozenset[str] = frozenset({"internal-only"})
    internal_parent_id: str | None = None
    external_parent_id: str | None = None


def normalise_site(value: str) -> str:
    """Accept `team.atlassian.net` or any URL on the site, and return `https://host`."""
    value = value.strip()
    parts = urlsplit(value if "://" in value else f"https://{value}")
    if parts.scheme != "https" or not parts.hostname:
        raise ConfigError(f"ATLASSIAN_SITE must be an https address, got {value!r}")
    return f"https://{parts.netloc}"


def load_config(env: Mapping[str, str] = os.environ, *, needs_space: bool = True) -> Config:
    required = ["ATLASSIAN_SITE", "ATLASSIAN_EMAIL", "ATLASSIAN_API_TOKEN", "JIRA_PROJECT"]
    if needs_space:
        required.append("CONFLUENCE_SPACE")
    missing = [name for name in required if not env.get(name, "").strip()]
    if missing:
        raise ConfigError(
            f"Missing settings: {', '.join(missing)}. Copy .env.example to .env and fill them in"
        )

    def get(name: str) -> str:
        return env.get(name, "").strip()

    labels = env.get("INTERNAL_LABELS", "internal-only")
    return Config(
        site=normalise_site(get("ATLASSIAN_SITE")),
        email=get("ATLASSIAN_EMAIL"),
        api_token=get("ATLASSIAN_API_TOKEN"),
        project=get("JIRA_PROJECT"),
        space=get("CONFLUENCE_SPACE"),
        product=get("PRODUCT_NAME") or get("JIRA_PROJECT"),
        internal_labels=frozenset(x.strip().lower() for x in labels.split(",") if x.strip()),
        internal_parent_id=get("CONFLUENCE_INTERNAL_PARENT_ID") or None,
        external_parent_id=get("CONFLUENCE_EXTERNAL_PARENT_ID") or None,
    )
