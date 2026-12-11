"""Settings: secrets from the environment, rules from one TOML file."""

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import SecretStr

GITHUB_API = "https://api.github.com"
DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "review_health.toml"


@dataclass(frozen=True)
class DetectorRules:
    """When a signal counts as unusual. The TOML file explains each value."""

    threshold: float
    watch: float  # the lowest |score| that is borderline; below it, usual
    relative_floor: float
    min_n: int
    absolute_floors: dict[str, float]  # by unit: hours, share, count, lines


@dataclass(frozen=True)
class Price:
    """Dollars per million tokens of each kind."""

    input: float
    output: float
    cache_write: float
    cache_read: float


@dataclass(frozen=True)
class AgentRules:
    """The model and the caps of one investigation. The TOML file explains each value."""

    model: str
    effort: Literal["low", "medium", "high", "xhigh", "max"]
    max_tokens: int  # of one reply, thinking included
    prices: dict[str, Price]  # by model ID
    max_tool_calls: int
    max_turns: int
    max_seconds: float
    max_dollars_per_run: float
    max_dollars_total: float

    @classmethod
    def from_toml(cls, table: dict[str, Any]) -> Self:
        prices = {model: Price(**price) for model, price in table["prices"].items()}
        return cls(**{name: value for name, value in table.items() if name != "prices"}, prices=prices)


@dataclass(frozen=True)
class Settings:
    github_token: SecretStr | None
    anthropic_api_key: SecretStr | None
    bot_logins: frozenset[str]
    """Extra bot logins, in lower case. GitHub logins ignore case."""
    test_path: re.Pattern[str]
    docs_path: re.Pattern[str]
    database_path: Path
    history_days: int
    detector: DetectorRules
    agent: AgentRules

    @classmethod
    def load(cls, environ: Mapping[str, str] = os.environ, config_path: Path = DEFAULT_CONFIG) -> Self:
        with config_path.open("rb") as file:
            rules = tomllib.load(file)
        token, key = environ.get("GITHUB_TOKEN"), environ.get("ANTHROPIC_API_KEY")
        return cls(
            github_token=SecretStr(token) if token else None,
            anthropic_api_key=SecretStr(key) if key else None,
            bot_logins=frozenset(login.lower() for login in rules["bots"]["extra_logins"]),
            test_path=re.compile(rules["paths"]["test"]),
            docs_path=re.compile(rules["paths"]["docs"]),
            database_path=Path(rules["store"]["database"]),
            history_days=rules["sync"]["history_days"],
            detector=DetectorRules(**rules["detector"]),
            agent=AgentRules.from_toml(rules["agent"]),
        )

    def secrets(self) -> list[str]:
        """Every secret value, so the logs can hide it."""
        return [secret.get_secret_value() for secret in (self.github_token, self.anthropic_api_key) if secret]
