"""Where Meko is reached, and that its token is never sent in clear off this computer."""

import pytest

from cleanforget.meko import Meko


def test_addresses_and_token(tmp_path):
    local = Meko("http://127.0.0.1:7777/", tmp_path / "unused", token="t")
    assert (local.mcp_url, local.api_url) == ("http://127.0.0.1:7777/mcp", "http://127.0.0.1:7777/api/v1")
    away = Meko("", tmp_path / "unused", "t", "https://mcp.example.com/mcp", "https://web.example.com/api/v1/")
    assert away.api_url == "https://web.example.com/api/v1" and away.http.trust_env
    with pytest.raises(ValueError, match="https"):
        Meko("http://meko.example.com", tmp_path / "unused", token="t")
