"""Environment-backed configuration.

Everything that differs between the personal test instance and the target
corporate instance lives here, so the switch is a .env edit rather than a
code change: base URLs (Jira and Confluence may sit on different hosts on
Data Center), deployment flavour, default project/board/space, the story
points custom field id, and TLS trust.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or contradictory."""


def _split(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(part.strip() for part in value.split(",") if part.strip())


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(value: str | None) -> int | None:
    if value is None or value.strip() == "":
        return None
    try:
        return int(value.strip())
    except ValueError as exc:  # pragma: no cover - defensive
        raise ConfigError(f"expected an integer, got {value!r}") from exc


@dataclass(frozen=True)
class Settings:
    jira_base_url: str
    confluence_base_url: str
    email: str
    api_token: str
    deployment: str  # "cloud" | "server"
    default_project_key: str | None
    default_board_id: int | None
    default_space_key: str | None
    default_parent_page_id: str | None
    story_points_field: str | None
    dor_labels: tuple[str, ...]
    dod_labels: tuple[str, ...]
    refinement_issue_types: tuple[str, ...]
    timeout: float
    verify: bool | str

    @property
    def is_cloud(self) -> bool:
        return self.deployment == "cloud"

    @property
    def jira_api_version(self) -> str:
        """Cloud speaks /rest/api/3; Data Center tops out at /rest/api/2."""
        return "3" if self.is_cloud else "2"

    def jira_url(self, path: str) -> str:
        return f"{self.jira_base_url}{path}"

    def confluence_url(self, path: str) -> str:
        return f"{self.confluence_base_url}{path}"


def _infer_deployment(declared: str | None, base_url: str) -> str:
    declared = (declared or "auto").strip().lower()
    if declared in {"cloud", "server", "datacenter", "data-center", "dc"}:
        return "cloud" if declared == "cloud" else "server"
    if declared != "auto":
        raise ConfigError(
            f"ATLASSIAN_DEPLOYMENT must be auto|cloud|server, got {declared!r}"
        )
    return "cloud" if ".atlassian.net" in base_url.lower() else "server"


def load_settings(env_file: str | None = None) -> Settings:
    """Read settings from the process environment (and .env if present)."""
    load_dotenv(env_file, override=False)

    base = (os.getenv("ATLASSIAN_BASE_URL") or "").strip().rstrip("/")
    jira_base = (os.getenv("JIRA_BASE_URL") or base).strip().rstrip("/")
    conf_base = (os.getenv("CONFLUENCE_BASE_URL") or "").strip().rstrip("/")

    if not jira_base:
        raise ConfigError(
            "Set ATLASSIAN_BASE_URL (or JIRA_BASE_URL) — see .env.example."
        )

    deployment = _infer_deployment(os.getenv("ATLASSIAN_DEPLOYMENT"), jira_base)

    if not conf_base:
        if not base:
            raise ConfigError(
                "Set CONFLUENCE_BASE_URL, or ATLASSIAN_BASE_URL to derive it from."
            )
        # Cloud serves Confluence under /wiki on the same host; Data Center
        # normally has a separate host, which must then be set explicitly.
        conf_base = f"{base}/wiki" if deployment == "cloud" else base

    email = (os.getenv("ATLASSIAN_EMAIL") or "").strip()
    token = (os.getenv("ATLASSIAN_API_TOKEN") or "").strip()
    if not email or not token:
        raise ConfigError(
            "Set ATLASSIAN_EMAIL and ATLASSIAN_API_TOKEN "
            "(Atlassian API token, used as HTTP basic auth)."
        )

    ca_bundle = (os.getenv("ATLASSIAN_CA_BUNDLE") or "").strip()
    verify: bool | str = ca_bundle or _bool(os.getenv("ATLASSIAN_VERIFY_SSL"), True)

    return Settings(
        jira_base_url=jira_base,
        confluence_base_url=conf_base,
        email=email,
        api_token=token,
        deployment=deployment,
        default_project_key=(os.getenv("JIRA_PROJECT_KEY") or "").strip() or None,
        default_board_id=_int(os.getenv("JIRA_BOARD_ID")),
        default_space_key=(os.getenv("CONFLUENCE_SPACE_KEY") or "").strip() or None,
        default_parent_page_id=(os.getenv("CONFLUENCE_PARENT_PAGE_ID") or "").strip()
        or None,
        story_points_field=(os.getenv("JIRA_STORY_POINTS_FIELD") or "").strip() or None,
        dor_labels=_split(os.getenv("REFINEMENT_DOR_LABELS")) or ("DOR",),
        dod_labels=_split(os.getenv("REFINEMENT_DOD_LABELS")) or ("DOD",),
        refinement_issue_types=_split(os.getenv("REFINEMENT_ISSUE_TYPES"))
        or ("Story", "Bug", "Task"),
        timeout=float(os.getenv("ATLASSIAN_TIMEOUT") or 30),
        verify=verify,
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
