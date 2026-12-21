"""Audit only observations from the three local tick domains of a shared-chest run."""

UUIDS = {"viewer": "5c600f7e-4923-3064-94cd-f39f84421167",
         "viewer2": "5ede89eb-1582-345c-8203-5af477fff4bd"}


def require(condition, reason):
    if not condition:
        raise ValueError("Chest timeline: " + reason)


def integer(value, low=0, high=2**63 - 1):
    require(type(value) is int and low <= value <= high, "invalid integer or tick")
    return value


def vector(values, size):
    require(isinstance(values, list) and len(values) == size, "invalid counts")
    return [integer(v) for v in values]


def state(row, server):
    if row == {"unavailable": True} and row["unavailable"] is True:
        return
    integer(row["windowId"], -1, 255)
    integer(row["playerStone"])
    require(type(row["cursorOccupied"]) is bool, "invalid cursor observation")
    if {"slot0", "cachedSlot0", "canClick"}.intersection(row):
        integer(row["slot0"], -1)
        integer(row["cachedSlot0"], -1)
        require(type(row["canClick"]) is bool, "invalid container permission observation")
    if server:
        require(type(row["quantityOnly"]) is bool, "missing quantity flag")
        if integer(row["checks"]):
            require(type(row["canInteract"]) is bool and row["eventResult"] in ("ALLOW", "DEFAULT", "DENY"),
                    "invalid Forge container check")
        else:
            require("canInteract" not in row and "eventResult" not in row, "event data without Forge checks")
    else:
        integer(row["guiInits"])
        require(type(row["chestGui"]) is bool, "invalid client GUI flag")


def history(data, first, last, *, server=False, world_end=False):
    """Check RLE structure without expanding ticks or assuming monotonic world clocks."""
    integer(first)
    integer(last, first)
    limit = 32 if server else 16
    runs = data["runs"]
    require(isinstance(runs, list) and 0 < len(runs) <= limit, "empty or oversized history")
    require(integer(data["samples"], 1) == last - first + 1, "wrong sample count")
    missing = integer(data["omittedTicks"])
    require(not missing or len(runs) == limit, "premature truncation")
    cursor = first
    events = unavailable = 0
    changes = []
    previous = None
    for i, row in enumerate(runs):
        begin = integer(row["first"], cursor, last)
        end = integer(row["last"], begin, last)
        gap = missing if i == limit // 2 else 0
        require(begin == cursor + gap, "unaccounted interval or overlapping runs")
        cursor = end + 1
        if world_end and row["state"].get("unavailable") is True:
            for key in ("worldFirst", "worldLast"):
                require(integer(row[key], -1, -1) == -1, "unpaired clock")
        else:
            integer(row["worldFirst"])
            integer(row["worldLast"])
        if begin == end:
            require(row["worldFirst"] == row["worldLast"], "inconsistent world time in one tick")
        sample = row["state"]
        state(sample, server)
        if sample.get("unavailable"):
            unavailable += end - begin + 1
        else:
            events += sample["checks" if server else "guiInits"] * (end - begin + 1)
        observation = {k: sample[k] for k in ("windowId", "playerStone", "slot0", "cachedSlot0", "canClick",
                                               "cursorOccupied", "quantityOnly", "chestGui", "unavailable") if k in sample}
        if gap or observation != previous:
            changes.append({"tick": begin, **observation})
            previous = observation
    require(cursor == last + 1, "missing tail")
    return {"samples": data["samples"], "omittedTicks": missing, "unavailableTicks": unavailable,
            "observedChecks" if server else "observedGuiInits": events, "changes": changes}


def at(history, tick):
    for row in history["runs"]:
        if row["first"] <= tick <= row["last"]:
            return row["state"]
    return None  # The only legal missing range was accounted for by history().


def verify_world(data, first, last):
    """The listener is attached at SERVER END, after the opening tick's WORLD END."""
    checked = history(data, first + 1, last, server=True, world_end=True)
    counters = [integer(data[k], 0, 0xffffffff) for k in ("openingCounter", "lastCounter")]
    require((counters[1] - counters[0]) % (1 << 32) == last - first, "world/server counter mismatch")
    gaps = data["gaps"]
    require(isinstance(gaps, dict) and set(gaps) == {"missing", "duplicate", "mismatch", "unreadable"},
            "unexpected world gap counters")
    missing = sum(integer(n) for n in gaps.values())
    require(checked["unavailableTicks"] <= missing <= checked["unavailableTicks"] + checked["omittedTicks"],
            "wrong world gap count")
    return dict(checked, openingCounter=counters[0], lastCounter=counters[1], gaps=gaps)


def slot_transition(server, world, window, start, end):
    """Locate the first directly observed adjacent 1 -> 0 pair, with no interpolation across gaps."""
    # State can change only at an RLE boundary. Previous SERVER END shifts those boundaries by one.
    points = {start + 1}
    for data, offsets in ((server, (0, 1)), (world, (0,))):
        for row in data["runs"]:
            points.update(row["first"] + offset for offset in offsets)

    def slot(sample):
        if sample is None or sample.get("windowId") != window:
            return None
        return sample.get("slot0")

    def brief(sample):
        return {key: sample[key] for key in ("slot0", "cachedSlot0", "playerStone", "canClick",
                                              "quantityOnly", "checks")}

    for tick in sorted(t for t in points if start < t <= end):
        prev, mid, curr = at(server, tick - 1), at(world, tick), at(server, tick)
        if slot(prev) == 1 and slot(mid) == 0:
            return {"from": "serverEnd", "fromTick": tick - 1, "to": "worldEnd", "toTick": tick,
                    "before": brief(prev), "after": brief(mid)}
        if slot(mid) == 1 and slot(curr) == 0:
            return {"from": "worldEnd", "fromTick": tick, "to": "serverEnd", "toTick": tick,
                    "before": brief(mid), "after": brief(curr)}
    return None


def check_window(sample, window, counts=None, *, client=False):
    if sample is None:
        return
    require(sample.get("windowId") == window and sample["cursorOccupied"] is False, "window or cursor changed")
    if client:
        require(sample["chestGui"] is bool(window), "unexpected chest screen")
    if window:
        require("slot0" in sample, "target chest not observed")
    if counts is not None:
        require([sample["playerStone"], sample["slot0"]] == counts, "observed counts differ from stage")


def slot_trace(segment, window, first, last, click_tick, previous):
    """Validate dirty callbacks in one local window. Never infer packets from these observations."""
    if segment == {"unavailable": True} and segment["unavailable"] is True:
        return
    require(isinstance(segment, dict) and set(segment) ==
            {"windowId", "initial", "callbacks", "omittedChanges", "changes"}, "bad slot trace fields")
    require(integer(segment["windowId"], 1, 255) == window, "different slot trace window")
    value = integer(segment["initial"], -1, 2**31 - 1)
    if previous is not None:
        require("unavailable" not in previous, "slot listener reattached")
        prior = previous["changes"][-1]["slot0"] if previous["changes"] else previous["initial"]
        require(value == prior, "interrupted slot trace")
    rows = segment["changes"]
    missing = integer(segment["omittedChanges"])
    require(isinstance(rows, list) and len(rows) <= 16 and (not missing or len(rows) == 16)
            and len(rows) + missing <= integer(segment["callbacks"]), "invalid slot change counts")
    tick = first
    for i, row in enumerate(rows):
        require(isinstance(row, dict) and set(row) == {"tick", "slot0", "localClick"}, "bad slot change fields")
        tick = integer(row["tick"], tick, last)
        current = integer(row["slot0"], -1, 2**31 - 1)
        require(current != value or i == 8 and missing, "redundant slot change")
        require(type(row["localClick"]) is bool and (not row["localClick"] or tick == click_tick),
                "slot change outside local click")
        value = current


def client_phase(phase, exchange, stage, user, window, previous, target_window, previous_slot):
    client = exchange["client"]
    row = stage[user]
    start, reply = integer(client["acceptedTick"], 1), integer(client["replyTick"], 1)
    first = start if previous is None else previous + 1
    require(first <= start <= reply and integer(row["client"]["clientTick"]) == reply,
            "bad client acceptance, receipt or idle interval")
    obs = client["observations"]
    summary = history(obs, first, reply)
    report = row["client"]
    require(integer(report["worldTick"]) == obs["runs"][-1]["worldLast"], "client world tick mismatch")
    if phase in ("inspect", "sync", "click"):
        require(integer(report["elapsedClientTicks"], 1, 200) == reply - start + 1 and report["slot"] == 0,
                "client stage duration or slot mismatch")
    allowed = {"open": {"openCallTick"}, "click": {"clickTick", "beforeClick", "afterClick"},
               "close": {"closeCallTick"}}.get(phase, set())
    if phase != "open":
        require(("slotTrace" in client) == (previous_slot is not None), "partial slot trace")
    if "slotTrace" in client:
        allowed.add("slotTrace")
        slot_trace(client["slotTrace"], target_window, reply if phase == "open" else first,
                   client.get("closeCallTick", reply), client.get("clickTick"), previous_slot)
    require(set(client) == allowed | {"acceptedTick", "replyTick", "observations"}, "missing or spurious call markers")
    counts = None
    if phase == "open":
        integer(client["openCallTick"], start + 1, reply - 1)
        check_window(at(obs, start), 0, client=True)
    elif phase == "close":
        require(integer(client["closeCallTick"]) == start < reply, "invalid close call tick")
    elif phase == "click":
        require(integer(client["clickTick"]) == start == reply - 1, "invalid click tick")
        require(vector(client["beforeClick"], 2) == report["before"]
                and vector(client["afterClick"], 2) == report["immediateCounts"], "click snapshots differ")
        check_window(at(obs, start), window, client["afterClick"], client=True)
        counts = vector(report["predictedCounts"], 2)
    else:
        counts = vector(report["counts"], 2)
    if phase != "close":
        require(integer(report["windowId"], 1, 255) == window, "different client window")
    check_window(at(obs, reply), window, counts, client=True)
    summary.update({k: v for k, v in client.items() if k != "observations"})
    if phase == "click":
        for key in ("slotCanTake", "clickReturnedStack", "predictedCounts", "sourceAlreadyEmpty"):
            summary[key] = report[key]
    return summary


def verify(step, record, *, required=False, failure=None):
    """Return a short change list. Missing traces are allowed only on legacy reports."""
    if "timeline" not in record:
        require(not required, "missing timeline")
        return None
    data = record["timeline"]
    require(isinstance(data, dict) and integer(data["version"]) == 1 and data["xyz"] == step["at"]
            and set(data["actors"]) == set(UUIDS), "version, coordinates or participants differ")
    stages = record if failure else record["stages"]
    phases = ["open"]
    if failure != "STACK_MISMATCH":
        phases.append("inspect")
        if step.get("race"):
            phases.extend(("click", "sync"))
        if not failure:
            phases.append("close")
    first = integer(stages["open"]["dispatchedTick"], 1)
    last = integer(stages[phases[-1]]["completedTick"], first + 1) + int(failure == "STACK_MISMATCH")
    if not failure:
        require(last == record["server"]["completedTick"], "server end tick differs")
    result = {"firstServerTick": first, "lastServerTick": last, "lastAgreement": data["lastAgreement"], "actors": {}}
    with_world = ["worldEnd" in data["actors"][user] for user in UUIDS]
    require(all(with_world) or not any(with_world), "partial world timeline")
    counters = None
    for index, (user, uuid) in enumerate(UUIDS.items()):
        track = data["actors"][user]
        exchanges, server = track["exchanges"], track["server"]
        require(track["uuid"] == uuid and set(exchanges) == set(phases), "wrong identity or incomplete phase set")
        window = integer(stages["open"][user]["server"]["windowId"], 1, 255)
        summary = {"windowId": window, "server": history(server, first, last, server=True), "exchanges": {}}
        if "worldEnd" in track:
            paired = summary["worldEnd"] = verify_world(track["worldEnd"], first, last)
            clock = (paired["openingCounter"], paired["lastCounter"])
            require(counters is None or counters == clock, "different server counters")
            counters = clock
        result["actors"][user] = summary
        previous = sent_after = previous_slot = None
        check_window(at(server, first), 0)
        for phase in phases:
            exchange = exchanges[phase]
            row = stages[phase]
            sent, received = integer(exchange["sentTick"], 1), integer(exchange["replyTick"], 1)
            require(set(exchange) == {"sentTick", "replyTick", "client"} and row[user]["source"] == "network_client"
                    and sent == row["dispatchedTick"] < received == row[user]["server"]["tick"] <= row["completedTick"]
                    and row["completedTick"] == max(row[u]["server"]["tick"] for u in UUIDS),
                    "invalid server dispatch or receipt")
            if sent_after is not None:
                require(sent == sent_after + (5 if phase == "sync" else 1), "unexpected server phase interval")
            sent_after = integer(row["completedTick"], sent + 1)
            expected_window = 0 if phase == "close" else window
            require(row[user]["server"]["windowId"] == expected_window, "different server window")
            if phase == "open":
                require(row[user]["server"]["xyz"] == step["at"], "different server chest")
            check_window(at(server, received), expected_window)
            client = client_phase(phase, exchange, row, user, expected_window, previous, window, previous_slot)
            previous = client["replyTick"]
            previous_slot = client.get("slotTrace")
            summary["exchanges"][phase] = {"sentTick": sent, "replyTick": received, "client": client}
            if phase in ("inspect", "sync"):
                key = "before" if phase == "inspect" else ("serverCounts" if failure else "after")
                counts = vector((record if failure else record["server"])[key], 3)
                check_window(at(server, sent_after), window, [counts[index], counts[2]])
        if failure == "STACK_MISMATCH":
            actual = vector(record["actual"], 3)
            require(actual[2] == 0, "negative fixture was not empty")
            check_window(at(server, last), window, [actual[index], 0])
        elif "worldEnd" in track and "click" in phases:
            summary["slot0Transition"] = slot_transition(server, track["worldEnd"], window,
                                                         stages["click"]["dispatchedTick"],
                                                         stages["sync"]["completedTick"])
    if failure == "STACK_MISMATCH":
        require(data["lastAgreement"] is None, "agreement before inspection")
    else:
        stage = "sync" if "sync" in phases and not failure else "inspect"
        counts = record["before"] if failure else record["server"]["after"]
        agreement = {"phase": stage, "serverTick": stages[stage]["completedTick"], "counts": counts,
                     "clientTicks": {u: stages[stage][u]["client"]["clientTick"] for u in UUIDS}}
        require(data["lastAgreement"] == agreement, "wrong last joint agreement")
    return result
