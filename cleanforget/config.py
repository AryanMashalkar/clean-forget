"""Settings from the environment, with defaults for the local setup."""

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name) or default


@dataclass(frozen=True)
class Config:
    meko_url: str = field(default_factory=lambda: _env("MEKO_URL", "http://127.0.0.1:7777"))
    meko_token_file: Path = field(
        default_factory=lambda: Path(_env("MEKO_TOKEN_FILE", "/home/user/mekohome/.meko/client.token"))
    )
    database_url: str = field(
        default_factory=lambda: _env(
            "CF_DATABASE_URL", "host=/home/user/pgdata port=5433 user=postgres dbname=cleanforget"
        )
    )
    secrets_dir: Path = field(default_factory=lambda: Path(_env("CF_SECRETS_DIR", str(ROOT / ".secrets"))))
    # Keep keyed hashes of erased identifiers, to stop them being written back.
    suppression: bool = field(default_factory=lambda: _env("CF_SUPPRESSION", "on") != "off")
    # Distinct contributors a lesson needs to outlive one of them being erased.
    k_threshold: int = field(default_factory=lambda: int(_env("CF_K_THRESHOLD", "3")))
