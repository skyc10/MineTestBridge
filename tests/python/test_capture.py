import base64
import io
import os
import struct
import unittest
import zlib

from mtb_test_support import FRAME, QueueTest, cli, frame_evidence, pixel_sample
from mtb import canonical, loads
from mtb_mcp.__main__ import Server


class CaptureTest(QueueTest):
    def test_world_and_legacy_frames(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                frame_evidence(self.root, legacy=legacy)
                picture = self.bridge.image(FRAME, "still")
                self.assertEqual(pixel_sample(), picture.data)
                self.assertEqual(0 if legacy else 1, picture.metadata["thirdPerson"])
                self.assertEqual(70 if legacy else 40, picture.metadata["fov"])
                self.assertTrue(picture.metadata["hudHidden"])
                self.assertNotIn("path", picture.metadata)
                self.assertNotIn("privateText", picture.metadata)
                self.assertNotIn("screenClass", picture.metadata)

    def test_gui_frame_metadata(self):
        frame_evidence(self.root, gui=True)
        picture = self.bridge.image(FRAME, "still")
        self.assertEqual("GuiChest", picture.metadata["screenClass"])
        self.assertEqual(3, picture.metadata["windowId"])
        self.assertTrue(picture.metadata["gui"])
        self.assertEqual((2, 1), (picture.metadata["width"], picture.metadata["height"]))
        self.assertNotIn("before", picture.metadata)

    def test_non_capture_step_and_unconfirmed_state_are_denied(self):
        frame_evidence(self.root, legacy=True, step_extra={"op": "client.pose"})
        self.error("CAPTURE_DENIED", self.bridge.image, FRAME, "still")
        for fields in ({"actorKind": "fake_player"}, {"actor": "alice"}, {"evidence": []},
                       {"completed": 0}, {"state": "INDETERMINATE", "verdict": "BLOCKED"}):
            frame_evidence(self.root, summary_extra=fields)
            self.error("CAPTURE_DENIED", self.bridge.image, FRAME, "still")
        frame_evidence(self.root, summary_extra={"verdict": "FAIL", "firstDifference": {"step": "later"}})
        self.assertEqual(pixel_sample(), self.bridge.image(FRAME, "still").data)

    def test_identity_and_limited_file_access(self):
        directory = frame_evidence(self.root)
        for step in (None, "/still", "../still", "CON", "still.png", "still:other", "x\\y"):
            self.error("INVALID_STEP_ID", self.bridge.image, FRAME, step)
        self.error("INVALID_TASK_ID", self.bridge.image, "../run", "still")
        self.error("CAPTURE_DENIED", self.bridge.image, FRAME, "other")
        frame_evidence(self.root, image_extra={"path": "../../../etc.png"})
        self.error("INVALID_CAPTURE", self.bridge.image, FRAME, "still")
        frame_evidence(self.root)
        original = directory / "visual/still.png"
        os.link(original, self.root / "other.png")
        self.error("UNSAFE_PATH", self.bridge.image, FRAME, "still")
        original.unlink()
        self.error("NOT_FOUND", self.bridge.image, FRAME, "still")

    def test_tampered_capture_or_record_is_rejected(self):
        directory = frame_evidence(self.root)
        original = directory / "visual/still.png"
        data = bytearray(original.read_bytes())
        data[-1] ^= 1
        original.write_bytes(data)
        self.error("INVALID_CAPTURE", self.bridge.image, FRAME, "still")
        frame_evidence(self.root)
        (directory / "scenario.json").write_bytes(b"{}")
        self.error("INVALID_REPORT", self.bridge.image, FRAME, "still")
        frame_evidence(self.root)
        events = directory / "events.jsonl"
        events.write_bytes(events.read_bytes().replace(b"CONFIRMED", b"ERROR"))
        self.error("INVALID_CAPTURE", self.bridge.image, FRAME, "still")
        frame_evidence(self.root)
        events.write_bytes(events.read_bytes().replace(b"viewer", b"other"))
        self.error("INVALID_CAPTURE", self.bridge.image, FRAME, "still")
        frame_evidence(self.root)
        events.write_bytes(events.read_bytes().replace(b'"width":2', b'"width":3'))
        self.error("INVALID_CAPTURE", self.bridge.image, FRAME, "still")
        frame_evidence(self.root)
        (directory / "environment.json").write_bytes(b"{}")
        self.error("INVALID_CAPTURE", self.bridge.image, FRAME, "still")

    def test_even_correct_sha_requires_complete_bounded_rgb_png(self):
        sample = pixel_sample()
        text = b"tEXt" + b"hidden"
        unwanted = struct.pack(">I", 6) + text + struct.pack(">I", zlib.crc32(text))
        for raw in (b"not a PNG", sample[:-1], sample + b"extra", sample[:-1] + b"x",
                    pixel_sample(pixels=b"\x05" + b"\0" * 6), pixel_sample(pixels=b"\0" * 200000),
                    pixel_sample(pixels=b"\0"), pixel_sample(extra=unwanted)):
            with self.subTest(size=len(raw)):
                frame_evidence(self.root, raw=raw)
                self.error("INVALID_CAPTURE", self.bridge.image, FRAME, "still")

    def test_rejects_mismatched_metadata(self):
        for overrides in ({"image_extra": {"bytes": 1}}, {"image_extra": {"sha256": "0" * 64}},
                          {"client_extra": {"height": 2}}, {"client_extra": {"width": 8388609}},
                          {"client_extra": {"hudHidden": False}}, {"client_extra": {"restored": False}},
                          {"client_extra": {"fov": 70}}, {"client_extra": {"thirdPerson": 2}},
                          {"gui": True, "server_extra": {"windowId": 4}},
                          {"gui": True, "client_extra": {"screenClass": "name with spaces"}},
                          {"gui": True, "client_extra": {"gui": False}}):
            with self.subTest(overrides=overrides):
                frame_evidence(self.root, **overrides)
                self.error("INVALID_CAPTURE", self.bridge.image, FRAME, "still")

    def test_cli_must_create_new_png(self):
        frame_evidence(self.root)
        destination = self.root / "export.png"
        result = cli(self.root, "image", FRAME, "still", "--out", str(destination))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(pixel_sample(), destination.read_bytes())
        self.assertEqual("image/png", loads(result.stdout)["mimeType"])
        destination.write_bytes(b"operator data")
        refusal = cli(self.root, "image", FRAME, "still", "--out", str(destination))
        self.assertEqual(2, refusal.returncode)
        self.assertEqual("OUTPUT_EXISTS", loads(refusal.stderr)["error"]["code"])
        self.assertEqual(b"operator data", destination.read_bytes())
        self.assertEqual(2, cli(self.root, "image", FRAME, "still").returncode)
        self.error("INVALID_OUTPUT", self.bridge.image(FRAME, "still").save, self.root / "bad.txt")

    def test_mcp_no_path_argument_or_raw_data_in_metadata(self):
        frame_evidence(self.root, gui=True)
        requests = [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"method": "notifications/initialized"},
        ]
        for index, extra in enumerate(({}, {"path": "foo.png"}, {"stepId": "../still"}), 2):
            requests.append({"id": index, "method": "tools/call", "params": {"name": "mtb_image",
                             "arguments": {"taskId": FRAME, "stepId": "still", **extra}}})
        inp = b"".join(canonical({"jsonrpc": "2.0", **r}) + b"\n" for r in requests)
        output = io.BytesIO()
        Server(self.root, output).serve(io.BytesIO(inp))
        replies = {item["id"]: item for item in map(loads, output.getvalue().splitlines())}
        result = replies[2]["result"]
        image, text = result["content"]
        self.assertEqual("image", image["type"])
        self.assertEqual(pixel_sample(), base64.b64decode(image["data"], validate=True))
        self.assertEqual(loads(text["text"]), result["structuredContent"])
        self.assertNotIn("data", result["structuredContent"])
        self.assertNotIn("privateText", text["text"])
        self.assertEqual([-32602, -32602], [replies[i]["error"]["code"] for i in (3, 4)])


if __name__ == "__main__":
    unittest.main()
