from __future__ import annotations

import logging
import platform
import subprocess

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# macOS Keychain service name used to store Groww secrets outside of .env /
# plain text. Populate with, e.g.:
#   security add-generic-password -s athena-research-platform -a GROWW_API_KEY -w
#   security add-generic-password -s athena-research-platform -a GROWW_TOTP_SECRET -w
_KEYCHAIN_SERVICE = "athena-research-platform"


def _read_keychain_secret(account: str) -> str | None:
    """Reads a secret from the macOS Keychain, if present. Returns None on any
    failure (wrong OS, item not found, `security` unavailable) so callers can
    fall back to env vars / mock mode without special-casing this lookup."""
    if platform.system() != "Darwin":
        return None
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", _KEYCHAIN_SERVICE, "-a", account, "-w"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    value = result.stdout.strip()
    return value or None


class Settings(BaseSettings):
    """Central configuration, loaded from environment variables / .env.

    Keeping every tunable here (rather than scattered constants) means the
    same codebase runs unchanged in local dev, Docker, and Cloud Run/Cloud
    Run Jobs on GCP -- only the environment differs.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings,
                                   dotenv_settings, file_secret_settings):
        # The recorder injects its private mounts into the process environment.
        def local_settings():
            return {k: v for k, v in dotenv_settings().items()
                    if not k.lower().startswith(("groww_", "indmoney_"))}

        return init_settings, env_settings, local_settings, file_secret_settings

    environment: str = "local"

    # SQLite locally by default; set to a Postgres/Cloud SQL/TimescaleDB DSN in prod.
    database_url: str = "sqlite:///./data/research.db"

    groww_api_key: str | None = Field(default=None, repr=False)
    groww_api_secret: str | None = Field(default=None, repr=False)
    groww_totp_secret: str | None = Field(default=None, repr=False)

    # MarketAux supplies pre-calculated entity sentiment from article text.
    # The free plan returns at most three articles and allows 100 requests/day.
    marketaux_api_token: str | None = None
    marketaux_max_articles: int = 3
    marketaux_domains: str = ""
    sentiment_refresh_minutes: int = 10

    ingestion_symbols: str = "NIFTY,BANKNIFTY"

    # Bump whenever feature-calculation logic changes so research code can
    # tell old and new feature vectors apart (see FeatureVector.feature_version).
    feature_version: str = "v3"

    @model_validator(mode="after")
    def _fill_secrets_from_keychain(self) -> "Settings":
        """Keep the optional macOS Keychain fallback for local development."""
        if not self.groww_api_key:
            found = _read_keychain_secret("GROWW_API_KEY")
            if found:
                self.groww_api_key = found
                logger.info("Loaded GROWW_API_KEY from macOS Keychain")
        if not self.groww_totp_secret:
            found = _read_keychain_secret("GROWW_TOTP_SECRET")
            if found:
                self.groww_totp_secret = found
                logger.info("Loaded GROWW_TOTP_SECRET from macOS Keychain")
        if not self.marketaux_api_token:
            found = _read_keychain_secret("MARKETAUX_API_TOKEN")
            if found:
                self.marketaux_api_token = found
                logger.info("Loaded MARKETAUX_API_TOKEN from macOS Keychain")
        return self

    @property
    def symbols(self) -> list[str]:
        return [s.strip().upper() for s in self.ingestion_symbols.split(",") if s.strip()]


settings = Settings()
