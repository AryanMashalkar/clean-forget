"""A small client for Meko's MCP tools (/mcp) and REST API (/api/v1)."""

import base64
import io
import json
import re
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx


class MekoError(RuntimeError):
    """A failed Meko call. The message carries the error code only, never the arguments."""


class MekoGone(MekoError):
    """Meko says the thing does not exist."""


# Fields Meko fills in itself. A customer called "Sam Learning" must not match a memory's state.
_STRUCTURAL = frozenset(
    "id hash state agent_id actor_id conversation_id message_id document_id user_id run_id session_id app_id "
    "role source source_type connector_id promoted_by promoted_at sha256 content_type status path type event "
    "memory_id created_at updated_at uploaded_at completed_at expiration_date embedding score raw_similarity_score "
    "distance match_type rerank_score".split()
)


def human_strings(value) -> list[str]:
    """Every string a person or agent may have written, in a record or a search reply."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() if k not in _STRUCTURAL for s in human_strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in human_strings(v)]
    return []


@dataclass
class Record:
    """One stored thing, as found in a datapack export."""

    store: str  # memory | promoted | conversation | knowledge | artifact
    id: str
    text: str  # everything Meko holds about it
    human: list[str]  # only what was written by a person or agent
    agent_id: str = ""
    sha256: str = ""


class Meko:
    def __init__(self, url: str, token_file: Path, token: str = "", mcp_url: str = "", api_url: str = ""):
        """url is a local Meko's. A linked service has the MCP and REST APIs at addresses of their own."""
        self.mcp_url = mcp_url or url.rstrip("/") + "/mcp"
        self.api_url = (api_url or url.rstrip("/") + "/api/v1").rstrip("/")
        local = [self._loopback(u) for u in (self.mcp_url, self.api_url)]
        self.local = all(local)
        for address, here in zip((self.mcp_url, self.api_url), local):
            if not here and not address.startswith("https://"):
                raise ValueError("a Meko that is not on this computer needs an https:// address: the token goes with every call")
        token = token or Path(token_file).read_text().strip()
        # A local Meko's token never goes through an HTTP proxy; a remote one is reached as the machine is set up.
        self.http = httpx.Client(headers={"Authorization": f"Bearer {token}"}, timeout=90, trust_env=not all(local))

    @staticmethod
    def _loopback(url: str) -> bool:
        return httpx.URL(url).host in ("127.0.0.1", "localhost", "::1")

    # -- transport ---------------------------------------------------------------------------

    def call(self, tool: str, *, unrecorded: bool = False, **args):
        """Call an MCP tool. unrecorded=True keeps a search's text out of Context Gaps."""
        headers = {"Accept": "application/json, text/event-stream"}
        if unrecorded:
            # Meko does not record the searches of a client with this header (docs/api.md).
            headers["X-Meko-Client"] = "kode"
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": args},
        }
        response = self.http.post(self.mcp_url, json=body, headers=headers)
        response.raise_for_status()
        data = response.json()
        if "error" in data:
            raise MekoError(f"{tool}: rpc error {data['error'].get('code')}")
        text = data["result"]["content"][0]["text"]
        try:
            reply = json.loads(text)
        except json.JSONDecodeError:
            raise MekoError(f"{tool}: unexpected reply") from None
        if data["result"].get("isError") or (isinstance(reply, dict) and "error" in reply):
            code = reply.get("error") if isinstance(reply, dict) else "error"
            raise MekoError(f"{tool}: {code}")
        return reply

    def rest(self, method: str, path: str, *, missing_ok: bool = False, **kwargs) -> httpx.Response:
        response = self.http.request(method, self.api_url + path, **kwargs)
        if response.status_code == 404 and missing_ok:
            return response
        if response.status_code == 404:
            raise MekoGone(f"{method} {path.split('?')[0]}: HTTP 404")
        if response.is_error:
            raise MekoError(f"{method} {path.split('?')[0]}: HTTP {response.status_code}")
        return response

    # -- the few multi-step operations --------------------------------------------------------

    def create_datapack(self, name: str, conversation_id: str) -> str:
        return self.call("datapack_create", conversation_id=conversation_id, name=name)["datapack_id"]

    def upload_document(self, datapack: str, conversation: str, path: Path, timeout: float = 60) -> str:
        """Upload a knowledge file, wait until it is indexed, and return its document id."""
        reply = self.call(
            "knowledgebase_upload_file", datapack_id=datapack, conversation_id=conversation, path=str(path)
        )
        key = reply["document_key"]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            docs = self.rest("GET", f"/datapacks/{datapack}/knowledge-bases/documents").json()
            for doc in docs["data"]["items"]:
                if doc["document_name"] == key:
                    if doc["status"] == "COMPLETED":
                        return doc["id"]
                    if doc["status"] == "FAILED":
                        raise MekoError("knowledge upload: indexing failed")
            time.sleep(0.2)
        raise MekoError("knowledge upload: indexing timed out")

    def export(self, datapack: str) -> dict[str, bytes]:
        """Every file of a datapack export: the independent view of what Meko still holds."""
        data = self.rest("GET", f"/datapacks/{datapack}/export").content
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def records(self, datapack: str) -> list[Record]:
        files = self.export(datapack)

        def rows(name: str) -> list[dict]:
            return [json.loads(line) for line in files.get(name, b"").decode().splitlines() if line]

        out: list[Record] = []

        def add(store, record_id, row, body="", sha256=""):
            raw = json.dumps(row, ensure_ascii=False) + ("\n" + body if body else "")
            # Ciphertext holds no wording, and its letters must not be matched as words.
            human = [] if re.fullmatch(r"CFENC1:[A-Za-z0-9+/=]+", body) else human_strings(row) + ([body] if body else [])
            out.append(Record(store, record_id, raw, human, row.get("agent_id") or "", sha256))

        for store, name in (("memory", "memories.jsonl"), ("promoted", "collective_memories.jsonl")):
            for row in rows(name):
                row.pop("embedding", None)
                add(store, row["id"], row)
        for row in rows("conversations.jsonl"):
            for turn in row.get("turns") or []:
                for chunk in turn.get("chunks") or []:
                    chunk.pop("embedding", None)
            add("conversation", row["id"], row)
        for row in rows("knowledge.jsonl"):
            doc_id = row.get("document_id") or row.get("id")
            if not doc_id:
                continue
            for chunk in row.get("chunks", []):
                chunk.pop("embedding", None)
            add("knowledge", doc_id, row, files.get(row.get("path", ""), b"").decode(errors="replace"))
        for row in rows("artifacts.jsonl"):
            body = files.get(row["path"], b"").decode(errors="replace")
            add("artifact", row["id"], row, body, row.get("sha256", ""))
        return out

    def get_artifact(self, datapack: str, conversation: str, content_hash: str) -> bytes:
        reply = self.call(
            "artifact_get", datapack_id=datapack, conversation_id=conversation, content_hash=content_hash
        )
        return base64.b64decode(reply["content_base64"])

    def delete(self, datapack: str, record: Record, conversation: str) -> bool:
        """Delete one record. False when this Meko build has no way to delete that kind."""
        if record.store == "memory":
            self.rest("DELETE", f"/memories/{record.id}?datapack_id={datapack}", missing_ok=True)
        elif record.store == "promoted":
            self.rest("DELETE", f"/promoted-memories/{record.id}?datapack_id={datapack}", missing_ok=True)
        elif record.store == "knowledge":
            self.rest("DELETE", f"/datapacks/{datapack}/knowledge-bases/documents/{record.id}", missing_ok=True)
        elif record.store == "conversation":
            self.call(
                "conversation_delete",
                datapack_id=datapack,
                agent_id=record.agent_id,
                conversation_id=record.id,
            )
        else:
            return False
        return True

    def questions(self, datapack: str) -> list[dict]:
        """Context Gaps: poorly answered searches, which hold the query text."""
        out, params = [], {"state": "all"}
        while True:
            data = self.rest("GET", f"/datapacks/{datapack}/questions", params=params).json()["data"]
            out += data["questions"]
            if not data["more"] or not data["questions"]:
                return out
            last = data["questions"][-1]
            params = {"state": "all", "after": last["last_at"], "after_key": last["key"]}

    def learnings(self, datapack: str) -> list[dict]:
        """Meko's learnings: memories nobody has kept or promoted yet (its review queue)."""
        out, page = [], 1
        while True:
            data = self.rest(
                "GET", "/memories", params={"datapack_id": datapack, "scope": "learnings", "page": page}
            ).json()["data"]
            out += data["memories"]
            if page >= data["total_pages"]:
                return out
            page += 1

    def keep(self, datapack: str, ids: list[str]) -> int:
        reply = self.rest("POST", "/keep-as-memory", json={"datapack_id": datapack, "memory_ids": ids})
        return reply.json()["data"]["updated"]

    def extractor(self) -> dict:
        """Whether Meko's self-learning (memory extraction) is on, and how many turns wait for it."""
        data = self.rest("GET", "/settings/memory-extractor").json()["data"]
        return {"enabled": data["enabled"], "queued_turns": data.get("queued", 0)}

    def calls(self, datapack: str) -> list[dict]:
        """Meko's call log, from the export: one row per tool call, with the memory ids a search returned."""
        lines = self.export(datapack).get("call_log.jsonl", b"").decode().splitlines()
        return [json.loads(line) for line in lines if line]

    def forget_asks(self, datapack: str, conversation: str) -> int:
        reply = self.rest(
            "DELETE", f"/datapacks/{datapack}/questions/asks", params={"conversation_id": conversation}
        )
        return reply.json()["data"]["deleted"]

