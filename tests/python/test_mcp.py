import io
import os
import subprocess
import sys
import unittest

from mtb_test_support import TASK, QueueTest, complete, environment
from mtb import canonical, loads
from mtb_mcp.__main__ import Server
from mtb_mcp.tools import TOOLS, call


def request(index, method, **params):
    return {"jsonrpc": "2.0", "id": index, "method": method, "params": params}


def start(version="2025-11-25"):
    return [request(1, "initialize", protocolVersion=version, capabilities={},
                    clientInfo={"name": "offline-test", "version": "1"}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"}]


def rpc(index, tool_name, **args):
    return request(index, "tools/call", name=tool_name, arguments=args)


def wire(messages):
    return b"".join((m if type(m) is bytes else canonical(m)) + b"\n" for m in messages)


class MCPTest(QueueTest):
    def exchange(self, messages):
        output = io.BytesIO()
        Server(self.root, output).serve(io.BytesIO(wire(messages)))
        return [loads(line) for line in output.getvalue().splitlines()]

    def test_stdio_process_does_not_log_on_stdout(self):
        messages = [*start(), request(2, "tools/list"), rpc(3, "mtb_status"),
                    rpc(4, "mtb_run", scenario=self.box), request(5, "ping")]
        proc = subprocess.run([sys.executable, "-B", "-m", "mtb_mcp", "--root", str(self.root)],
                              input=wire(messages), capture_output=True, timeout=15,
                              env={**os.environ, **environment()})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(b"", proc.stderr)
        result = {obj["id"]: obj["result"] for obj in map(loads, proc.stdout.splitlines())}
        self.assertEqual(set(range(1, 6)), result.keys())
        self.assertEqual(TOOLS, result[2]["tools"])
        self.assertTrue(result[3]["structuredContent"]["ready"])
        self.assertEqual(TASK, result[4]["structuredContent"]["taskId"])
        self.assertEqual({}, result[5])
        self.assertTrue(self.bridge.run(self.box)["duplicate"])

    def test_bad_messages_and_old_protocol(self):
        replies = self.exchange([b"{}", b"{broken", b'{"a":1,"a":2}', rpc(7, "mtb_status"),
                                 *start("2024-11-05"), rpc(2, "mtb_status")])
        self.assertEqual([-32600, -32700, -32700, -32002], [r["error"]["code"] for r in replies[:4]])
        self.assertEqual("2024-11-05", replies[-2]["result"]["protocolVersion"])
        self.assertNotIn("structuredContent", replies[-1]["result"])
        self.assertTrue(loads(replies[-1]["result"]["content"][0]["text"])["ready"])

    def test_arguments_restricted(self):
        bad = [
            rpc(2, "mtb_report", taskId=TASK, name="../status.json"),
            rpc(3, "mtb_status", root="elsewhere"),
            rpc(4, "mtb_result", taskId="../bad"),
            rpc(5, "mtb_snapshot", at=[True, 80, 8], size=[1, 2, 1]),
            rpc(6, "mtb_discover", kind="blocks", timeoutSeconds=61),
            rpc(7, "mtb_exec", command="invalid"),
            rpc(8, "mtb_run", scenario=self.box, waitSeconds=-1),
            rpc(9, "mtb_cancel", taskId=TASK, path="../../"),
        ]
        replies = self.exchange([*start(), *bad])
        self.assertEqual([-32602] * len(bad), [r["error"]["code"] for r in replies[1:]])
        self.assertFalse((self.root / "requests").exists())

    def test_transport_timeout_does_not_forge_verdict(self):
        replies = self.exchange([*start(), rpc(2, "mtb_run", scenario=self.box, waitSeconds=0.01)])
        output = replies[-1]["result"]["structuredContent"]
        self.assertEqual("QUEUED", output["state"])
        self.assertFalse(output["done"])
        self.assertNotIn("verdict", output)

    def test_protocol_errors_are_tool_errors(self):
        self.box["steps"][0]["at"] = [42, 256, 8]
        result = self.exchange([*start(), rpc(2, "mtb_run", scenario=self.box)])[-1]["result"]
        self.assertTrue(result["isError"])
        self.assertEqual("OUT_OF_BOUNDS", result["structuredContent"]["error"]["code"])
        self.assertFalse((self.root / "requests").exists())

    def test_paged_report_and_compact_result(self):
        self.bridge.run(self.box)
        run = complete(self.root, results={"big": "蓝图" * 100000}, verdict="FAIL",
                       firstDifference={"step": "check", "xyz": [8, 80, 8]})
        reply = call(self.bridge, "mtb_result", {"taskId": TASK})
        self.assertTrue(reply["compact"])
        self.assertEqual("FAIL", reply["verdict"])
        self.assertEqual([8, 80, 8], reply["firstDifference"]["xyz"])
        parts = []
        offset = 0
        while True:
            page = call(self.bridge, "mtb_report", {"taskId": TASK, "name": "report.md",
                                                   "offset": offset, "limit": 3})
            parts.append(page["text"])
            offset = page["nextOffset"]
            if page["complete"]:
                break
        self.assertEqual((run / "report.md").read_bytes().decode("utf-8"), "".join(parts))


if __name__ == "__main__":
    unittest.main()
