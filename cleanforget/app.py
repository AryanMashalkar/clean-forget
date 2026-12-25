"""Wiring: one object holding the configured services."""

from .agents import Team
from .config import Config
from .db import DB
from .eraser import Eraser
from .gateway import Gateway
from .llm import from_env
from .meko import Meko
from .playbook import Playbook
from .vault import Vault


class App:
    def __init__(self, config: Config | None = None):
        self.config = config or Config()
        self.db = DB(self.config.database_url)
        self.vault = Vault(self.db, self.config.secrets_dir, self.config.suppression)
        self.meko = Meko(self.config.meko_url, self.config.meko_token_file, self.config.meko_token,
                         self.config.meko_mcp_url, self.config.meko_api_url)
        self.gateway = Gateway(self.db, self.vault, self.meko)
        self.llm = from_env()
        self.eraser = Eraser(self.gateway, self.llm, self.config.k_threshold,
                             Playbook(self.meko, self.config.playbook))

    def datapack(self, role: str) -> str:
        """The customer or brand datapack, created on first use."""
        with self.db.lock(exclusive=True):
            existing = self.db.datapacks(role)
            return existing[-1] if existing else self.gateway.create_datapack(role)

    def team(self, customer: str | None = None, brand: str | None = None) -> Team:
        return Team(self.gateway, self.llm, customer or self.datapack("customer"), brand or self.datapack("brand"))
