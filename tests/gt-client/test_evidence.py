"""Synthetic unit fixtures only. Do not write them into a game run directory."""
import unittest

from evidence import AT, NAME, audit_camera, audit_furnace, audit_hand, environment


def hand(selected=2, empty=True):
    return {"selected": selected, "empty": empty, "count": 0 if empty else 1, "cursorOccupied": False,
            "containerOpen": False, "hasEmptySlot": True}


def change(start):
    changed = start != 2
    return {"online": {key: {"hand": hand(start, not changed)} for key in ("client", "server")},
            "hand": {"client": {"previousSlot": start, "hand": hand(), "changed": changed,
                                "method": "PlayerControllerMP.updateController" if changed else "already_empty"},
                     "server": {"previousSlot": start, "hand": hand(), "confirmed": True}},
            "pose": {key: {"hand": hand()} for key in ("client", "server")}}


def read(tick):
    return {"tick": tick, "xyz": AT, "source": "gregtech.tile", "name": NAME, "block": "gregtech:gt.blockmachines",
            "metaTileId": 261, "meta": 1, "facing": "SOUTH", "energy": {"capacity": 2048, "stored": 0},
            "progress": {"active": False}, "inventory": {"offset": 0, "hasMore": False, "size": 1,
                                                        "slots": [{"slot": 0, "empty": True}]}}


def window(tick):
    return {"xyz": AT, "client": {"clientTick": tick + 90, "windowId": 5, "owner": "gregtech", "slotCount": 1,
                                 "panel": NAME, "screenClass": "GuiContainerWrapper", "controls": [],
                                 "widgetCount": 3, "panelBounds": {"width": 10, "height": 20},
                                 "buttonWidgets": 0, "slotWidgets": 0, "progressWidgets": 0, "truncated": False},
            "server": {"tick": tick, "xyz": AT, "name": NAME, "windowId": 5, "reading": "before", "confirmed": True,
                       "slotCount": 1}}


def paired():
    results = {"before": read(1), "during": read(4), "after": read(9),
               "opened": window(2), "layout": window(3), "matched": window(6), "closed": window(7),
               "screen": {"client": {"screen": "world"}, "server": {"windowId": 0}}}
    results["matched"]["server"]["captureSha256"] = "a" * 64
    for side in ("client", "server"):
        results["closed"][side]["closed"] = True
    shot = {"gui": True, "windowId": 5, "screenClass": "GuiContainerWrapper", "sha256": "a" * 64,
            "clientTick": 95, "serverTick": 5}
    return results, shot


class AuditChecks(unittest.TestCase):
    def test_historical_and_preview_versions_are_separate(self):
        for version in ("0.1.0", "0.2.0", "0.2.1", "0.3.0", "0.4.0", "0.5.0", "1.0.0"):
            record = {"world":"MTB_Test", "side":"dedicated_server", "mode":"real_ticks", "protocol":"1.0",
                      "mods":{"gregtech":"5.09.54.279","modularui2":"2.3.99-1.7.10","minetestbridge":version},
                      "adapters":dict.fromkeys(("gt","client","gtclient"),version)}
            environment(record)
            record["adapters"]["gt"] = "0.1.0" if version=="0.2.0" else "0.2.0"
            with self.assertRaises(ValueError):
                environment(record)

    def test_camera(self):
        view = {"id": "test", "at": [10, 76, 80], "yaw": 180, "pitch": 30}
        result = {key: {"position": [10.5, 76, 80.5], "yaw": -180, "pitch": 30.1} for key in ("client", "server")}
        audit_camera(view, result)
        with self.assertRaises(ValueError):
            audit_camera(None, result)
        result["server"]["yaw"] = -175
        with self.assertRaises(ValueError):
            audit_camera(view, result)
        result["server"]["yaw"] = 180
        result["client"]["position"][0] += 1
        with self.assertRaises(ValueError):
            audit_camera(view, result)

    def test_hotbar(self):
        self.assertTrue(audit_hand(change(0))["changed"])
        self.assertFalse(audit_hand(change(2))["changed"])
        for step, side, key, wrong in [("online", "client", "selected", 1), ("pose", "server", "empty", False),
                                       ("hand", "server", "selected", 8), ("hand", "client", "cursorOccupied", True)]:
            obj = change(0)
            obj[step][side]["hand"][key] = wrong
            with self.subTest(step=step, side=side, key=key), self.assertRaises(ValueError):
                audit_hand(obj)

    def test_pairing(self):
        self.assertEqual(audit_furnace(*paired())["windowId"], 5)
        for key, wrong in [("windowId", 1), ("sha256", "b" * 64), ("screenClass", "GuiChest"),
                           ("clientTick", 99), ("serverTick", 9), ("gui", False)]:
            obj, shot = paired()
            shot[key] = wrong
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit_furnace(obj, shot)

    def test_server_readbacks(self):
        for step, key, value in [("before", "block", "minecraft:chest"), ("after", "facing", "WEST"),
                                 ("during", "xyz", [101, 120, 100]), ("during", "tick", 10)]:
            obj, shot = paired()
            obj[step][key] = value
            with self.subTest(step=step, key=key), self.assertRaises(ValueError):
                audit_furnace(obj, shot)
        obj, shot = paired()
        for step in ("before", "during", "after"):
            obj[step]["inventory"]["slots"][0]["empty"] = False
        with self.assertRaises(ValueError):
            audit_furnace(obj, shot)

    def test_window(self):
        for step, side, key, value in [("layout", "client", "owner", "other"), ("closed", "client", "closed", False),
                                       ("opened", "server", "confirmed", False), ("matched", "server", "reading", "other"),
                                       ("matched", "client", "windowId", 6), ("screen", "client", "screen", "other")]:
            obj, shot = paired()
            obj[step][side][key] = value
            with self.subTest(step=step, side=side, key=key), self.assertRaises(ValueError):
                audit_furnace(obj, shot)


if __name__ == "__main__":
    unittest.main()
