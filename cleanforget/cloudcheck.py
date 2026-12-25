"""`make cloud-check`: try each thing Clean Forget needs from the configured Meko and model.

It writes only made-up text into a datapack of its own and deletes that datapack afterwards. It prints
no token. Point it elsewhere with MEKO_MCP_URL, MEKO_API_URL and MEKO_TOKEN (see DEPLOY.md).
"""

import base64
import json
import sys
import tempfile
import uuid
from pathlib import Path

from .config import Config
from .llm import from_env
from .meko import Meko


def _why(error: Exception) -> str:
    response = getattr(error, "response", None)
    if response is not None:
        return f"HTTP {response.status_code}"
    return f"{type(error).__name__}: {str(error)[:160]}"


def checks(meko: Meko, report) -> None:
    conversation = uuid.uuid4().hex
    made: dict = {}

    def step(name, run, needed=True):
        try:
            made[name] = run()
            report("ok  ", name, "")
        except Exception as error:  # every failure is a finding, whatever its kind
            report("FAIL" if needed else "no  ", name, _why(error))

    def tool(name, **args):
        return meko.call(name, datapack_id=made["datapack"], conversation_id=conversation, **args)

    def tools_list():
        reply = meko.http.post(
            meko.mcp_url, headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        reply.raise_for_status()
        return [t["name"] for t in reply.json()["result"]["tools"]]

    step("reach the MCP server with this token", tools_list)
    step("datapack", lambda: meko.create_datapack(f"cf-check-{uuid.uuid4().hex[:8]}", conversation))
    if "datapack" not in made:
        report("FAIL", "everything else", "not tried: no datapack could be made")
        return
    made["datapack"] = made.pop("datapack")
    try:
        def talk():
            made_id = tool("conversation_create", agent_id="research", title="check")["id"]
            meko.call(
                "conversation_add_message", datapack_id=made["datapack"], conversation_id=made_id,
                agent_id="research", input="Which hours suit customers?", output="Mornings.",
                reasoning="A made-up check.", plan=["answer"],
            )
            return made_id

        def memory():
            return tool("memory_add", agent_id="research", text="Made-up check: customers like mornings.",
                        metadata=json.dumps({"cf": "check"}))["results"][0]["id"]

        step("conversation with reasoning and plan", talk)
        step("memory", memory)
        step("memory search with filters (self-learning loop)", lambda: tool(
            "memory_search", agent_id="research", query="mornings", filters=json.dumps({"cf": "check"}))["results"][0])
        step("context_search", lambda: tool("context_search", agent_id="research", query="mornings")["results"])

        def upload():
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "check.md"
                path.write_text("Made-up check: festival offers go out in the morning.\n")
                return meko.upload_document(made["datapack"], conversation, path)

        step("knowledge upload by file path", upload)
        step("artifact", lambda: tool("artifact_put", agent_id="copy", filename="check.txt", content_type="text/plain",
                                      content_base64=base64.b64encode(b"made-up check").decode())["artifact_id"])
        dp = made["datapack"]
        step("REST: conversation trace", lambda: meko.rest(
            "GET", f"/datapacks/{dp}/conversations/{made['conversation with reasoning and plan']}").json()["data"])
        step("REST: datapack export (erasure cannot run without it)", lambda: meko.records(dp))
        step("REST: Context Gaps", lambda: meko.questions(dp))
        step("REST: learnings queue", lambda: meko.learnings(dp))
        step("REST: memory extractor setting", meko.extractor)
        step("REST: call-contents setting (Try to get them back)",
             lambda: meko.rest("GET", "/settings/call-contents").json()["data"], needed=False)
        step("promote a memory", lambda: tool("memory_promote", agent_id="copy", memory_ids=[made["memory"]])["inserted_ids"][0])
        step("REST: delete a promoted memory", lambda: meko.rest("DELETE", f"/promoted-memories/{made['memory']}?datapack_id={dp}"))
        step("REST: delete a memory", lambda: meko.rest(
            "DELETE", f"/memories/{memory()}?datapack_id={dp}"))
        step("REST: delete a knowledge document", lambda: meko.rest(
            "DELETE", f"/datapacks/{dp}/knowledge-bases/documents/{made['knowledge upload by file path']}"))
        step("delete a conversation", lambda: meko.call(
            "conversation_delete", datapack_id=dp, agent_id="research",
            conversation_id=made["conversation with reasoning and plan"]))
    finally:
        step("delete the check's datapack", lambda: meko.call(
            "datapack_delete", datapack_id=made["datapack"], conversation_id=conversation))


def main() -> None:
    config = Config()
    failed = []

    def report(mark, name, detail):
        print(f"{mark}  {name}" + (f"  ({detail})" if detail else ""))
        if mark == "FAIL":
            failed.append(name)

    try:
        meko = Meko(config.meko_url, config.meko_token_file, config.meko_token, config.meko_mcp_url, config.meko_api_url)
        print(f"Meko: MCP {meko.mcp_url}, REST {meko.api_url}")
        checks(meko, report)
    except (OSError, ValueError) as error:
        report("FAIL", "Meko configuration", _why(error))
    llm = from_env()
    if llm.name == "offline":
        print("--    language model: none configured, so fixed offline rules are used (CF_LLM_URL, CF_LLM_API_KEY)")
    else:
        try:
            llm.lesson(["a customer prefers mornings"])
            report("ok  ", "language model answers", "")
        except Exception as error:
            report("FAIL", "language model answers", _why(error))
    print(f"\n{len(failed)} needed check(s) failed." if failed else "\nEvery needed check passed.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
