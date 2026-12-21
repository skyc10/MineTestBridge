"""Synthetic negative checks for offline fault evidence. No game classes are loaded."""
from copy import deepcopy
import unittest

from fault_audit import logistics, reloaded, stack, trip


def point(site, tick, raw, supply, ins, outs, *, west=True, active=False, stalled=False):
    x, y, z = site
    machine = dict(xyz=site, tick=tick, metaTileId=261, inputVoltage=32, acceptsEast=True,
                   rawEU=raw, active=active, stuttering=stalled, input=stack(5, ins, "minecraft:cobblestone"),
                   output=stack(6, outs))
    source = dict(xyz=[x+1, y, z], tick=tick, metaTileId=171, outputVoltage=32, occupiedSlots=4,
                  totalEU=supply, emitsWest=west, facing="WEST" if west else "EAST")
    return dict(xyz=site, tick=tick, source=source, machine=machine, totalEU=raw+supply)


def outage():
    at = [104, 116, 104]
    cut = point(at, 30, 316, 399650, 0, 0, west=False, active=True)
    cut["machine"].update(progress=1, duration=128, euPerTick=4)
    restored = point(at, 335, 0, 399650, 0, 0, stalled=True)
    for row, west in ((cut,True), (restored,False)):
        old = deepcopy(row)
        old["source"].update(facing="WEST" if west else "EAST", emitsWest=west)
        row["switch"] = dict(path="onWrenchRightClick", actor="alice", before=old,
                             **{"from":old["source"]["facing"],"to":row["source"]["facing"]})
    return dict(start=point(at, 0, 0, 400000, 1, 0), cut=cut,
                off=point(at,235,0,399650,0,0,west=False,stalled=True),
                held=point(at,330,0,399650,0,0,west=False,stalled=True),
                restore=restored, end=point(at,710,2048,396800,0,1))


def output(bulk):
    at = [104,124,104] if bulk else [108,120,104]
    x, y, z = at
    count = 64 if bulk else 8
    t = 8500 if bulk else 325
    hopper = dict(xyz=[x,y-1,z], block="minecraft:hopper")
    chest = dict(xyz=[x,y-2,z], block="minecraft:chest")
    data = dict(start=point(at, 0, 0, 400000, count, 0), drain=dict(hopper,meta=0),
                locked=dict(hopper,meta=8,tick=20), open=dict(hopper,meta=0,tick=t+40),
                hopper=dict(hopper,slots=[]), transit=dict(hopper,slots=[]), chest=dict(chest,slots=[]),
                mid=dict(chest,slots=[stack(0,2)]), delivered=dict(chest,slots=[stack(0,count)]),
                actor=dict(slots=[]), held=point(at,t,2048,358000,1 if bulk else 5,64 if bulk else 2,active=not bulk),
                resumed=point(at,t+50,2032,357960,0,0,active=True),
                end=point(at,t+930,2048,357000,0,0))
    data["fit"] = dict(actor="alice", kind="server_actor", networked=False, handled=True, injected=False,
                       method="ItemInWorldManager.activateBlockOrUseItem", face=1,
                       events=[dict(event="RIGHT_CLICK_BLOCK",xyz=chest["xyz"],cancelled=False),
                               dict(event="PLACE",xyz=hopper["xyz"],cancelled=False)])
    for action, old, new in (("lock","air","redstone_block"), ("unlock","redstone_block","air")):
        data[action] = dict(method="redstone_input", xyz=[x-1,y-1,z], block="minecraft:"+new,
                            before=dict(xyz=[x-1,y-1,z],block="minecraft:"+old))
    if bulk:
        data["delivered"]["slots"].append(stack(1,1))
        data.update(bulk=point(at,8220,2048,358000,0,64),extra=point(at,8250,2048,358000,1,64))
    return data


class FaultEvidence(unittest.TestCase):
    def test_disconnect(self):
        self.assertEqual(trip(outage())["deliveredToOutput"],1)

    def test_no_fake_outage(self):
        for where, key, value in (("cut","rawEU",2048), ("held","stuttering",False),
                                  ("off","output",stack(6,1)), ("restore","duration",64)):
            data = outage()
            data[where]["machine"][key] = value
            with self.subTest(where=where), self.assertRaises(ValueError):
                trip(data)

    def test_delivery(self):
        for bulk, count in ((False,8), (True,65)):
            self.assertEqual(logistics(output(bulk),bulk)["delivered"],count)

    def test_native_placement_and_lock(self):
        data = output(False)
        data["fit"]["events"][1]["cancelled"] = True
        with self.assertRaisesRegex(ValueError,"NO_NATIVE_PLACEMENT"):
            logistics(data)
        data = output(False)
        data["unlock"]["block"] = "minecraft:redstone_block"
        with self.assertRaisesRegex(ValueError,"NO_REDSTONE_CHANGE"):
            logistics(data)

    def test_shortcut_or_duplication(self):
        for key in ("hopper", "transit", "actor", "chest", "delivered"):
            data = output(True)
            data[key]["slots"].append(stack(2,1))
            with self.subTest(key=key), self.assertRaises(ValueError):
                logistics(data,True)

    def test_reload_accounts_for_chest(self):
        data = output(True)
        for key in ("machine","source"):
            data["end"][key].update(name=key,block="gt",facing="WEST")
        for key in ("transit","delivered"):
            data[key].update(meta=0)
        after = deepcopy(data)
        env = dict(worldSession="first",instance="island",jarSha256="digest",build={},adapters={})
        reboot = dict(env,worldSession="second",capabilities=["gt.powerRead"])
        reloaded("drain",data,env,after,reboot)
        with self.assertRaisesRegex(ValueError,"UNSAFE_RELOAD"):
            reloaded("drain",data,env,after,dict(reboot,capabilities=["gt.powerSetup"]))
        after["delivered"]["slots"].pop()
        with self.assertRaisesRegex(ValueError,"DELIVERY_CHANGED"):
            reloaded("drain",data,env,after,reboot)

    def test_missing_order(self):
        for full in (False,True):
            data = output(full)
            data["held"]["machine"]["input"] = stack(5,0)
            with self.assertRaises(ValueError):
                logistics(data,full)


if __name__ == "__main__":
    unittest.main()
