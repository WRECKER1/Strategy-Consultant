"""Start the connector exactly as the Claude desktop app does (a separate
process over stdio) and check that it answers. Used by setup.bat and
`orgfit selfcheck`. Prints PASS/FAIL with a reason."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EXPECTED = {"list_cases", "list_runs", "start_run", "run_status", "list_pending_tasks", "get_task",
            "submit_result", "resume_run"}


def main() -> int:
    try:
        import anyio
        from mcp import Client, StdioServerParameters
    except ImportError as e:
        print(f"SELF-CHECK FAIL: package missing ({e}). Run setup.bat again.")
        return 1

    async def probe():
        params = StdioServerParameters(command=sys.executable, args=[str(REPO / "mcp_server" / "server.py")],
                                       env={"PYTHONIOENCODING": "utf-8"})
        async with Client(params) as c:
            tools = {t.name for t in (await c.list_tools()).tools}
            cases = await c.call_tool("list_cases", {})
            return tools, cases

    try:
        tools, cases = anyio.run(probe)
    except Exception as e:  # noqa: BLE001 - report anything to the tester
        print(f"SELF-CHECK FAIL: the connector did not start or answer: {type(e).__name__}: {e}")
        return 1
    missing = EXPECTED - tools
    if missing or cases.is_error:
        print(f"SELF-CHECK FAIL: missing tools {sorted(missing)} or list_cases error")
        return 1
    print(f"SELF-CHECK PASS: connector starts and answers ({len(tools)} tools).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
