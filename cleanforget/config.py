"""Settings from the environment, with defaults for the local setup."""

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name) or default


# Where scripts/meko.sh and scripts/postgres.sh put things when nothing else is said.
def _token_file() -> str:
    home = _env("MEKO_HOME", str(ROOT / ".local" / "mekohome"))
    return str(Path(home) / ".meko" / "client.token")


def _database(name: str = "cleanforget") -> str:
    local = "/var/tmp/cleanforget-pg" if os.getuid() == 0 else str(ROOT / ".local" / "pg")
    return f"host={_env('CF_PGDIR', local)} port={_env('CF_PGPORT', '5433')} user=postgres dbname={name}"


def test_database_url() -> str:
    return _env("CF_TEST_DATABASE_URL", _database("cleanforget_test"))


@dataclass(frozen=True)
class Config:
    meko_url: str = field(default_factory=lambda: _env("MEKO_URL", "http://127.0.0.1:7777"))
    meko_token_file: Path = field(
        default_factory=lambda: Path(_env("MEKO_TOKEN_FILE", _token_file()))
    )
    # For a Meko that is not the local one: the token itself (instead of the file) and separate addresses.
    meko_token: str = field(default_factory=lambda: _env("MEKO_TOKEN", ""), repr=False)
    meko_mcp_url: str = field(default_factory=lambda: _env("MEKO_MCP_URL", ""))
    meko_api_url: str = field(default_factory=lambda: _env("MEKO_API_URL", ""))
    database_url: str = field(
        default_factory=lambda: _env("CF_DATABASE_URL", _database())
    )
    secrets_dir: Path = field(default_factory=lambda: Path(_env("CF_SECRETS_DIR", str(ROOT / ".secrets"))))
    # The Meko datapack that keeps what erasures have learnt ("off" to learn nothing).
    playbook: str = field(default_factory=lambda: _env("CF_PLAYBOOK", "cf-erasure-playbook"))
    # Keep keyed hashes of erased identifiers, to stop them being written back.
    suppression: bool = field(default_factory=lambda: _env("CF_SUPPRESSION", "on") != "off")
    # Distinct contributors a lesson needs to outlive one of them being erased.
    k_threshold: int = field(default_factory=lambda: int(_env("CF_K_THRESHOLD", "3")))
