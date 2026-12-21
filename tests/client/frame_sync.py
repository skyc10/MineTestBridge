"""Audit one completed loopback renderer barrier, including a failed overlap check."""
from __future__ import annotations

ACTORS = ("viewer", "viewer2")
SAMPLE = ("frames", "acceptedMs", "startedMs", "endedMs", "clientTick")


def require(ok, reason):
    if not ok:
        raise ValueError("Frame sync: " + reason)


def integers(row, *keys):
    require(isinstance(row, dict) and all(type(row.get(k)) is int for k in keys), "missing integer field")


def verify(step, sync, *, result=None):
    """Only complete, non-overlapping measurements qualify for the explicit failure audit."""
    integers(sync, "version", "requestedFrames", "warmupFrames", "leadMs")
    require(sync["version"] == 1 and sync["requestedFrames"] == step["frames"]
            and sync["warmupFrames"] == 8 and sync["leadMs"] == 500, "unexpected sampling plan")
    ready, sample = sync.get("ready"), sync.get("frames")
    for row in (ready, sample):
        integers(row, "dispatchedTick", "dispatchedMs", "completedTick", "completedMs")
        require(0 <= row["dispatchedTick"] < row["completedTick"]
                and 0 < row["dispatchedMs"] <= row["completedMs"], "invalid server window")
        if row is sample:
            integers(row, "releaseMs", "signedOverlapMs")
            require(ready["completedTick"] < row["dispatchedTick"] and ready["completedMs"] <= row["dispatchedMs"]
                    and row["releaseMs"] == row["dispatchedMs"] + sync["leadMs"], "bad release or early dispatch")
        for actor in ACTORS:
            c = row.get(actor)
            integers(c, *SAMPLE, "replyTick", "replyMs")
            require(c.get("state") == "complete" and c["clientTick"] > 0
                    and row["dispatchedTick"] < c["replyTick"] <= row["completedTick"]
                    and row["dispatchedMs"] <= c["acceptedMs"] <= c["startedMs"]
                    <= c["endedMs"] <= c["replyMs"] <= row["completedMs"], "unexpected reply order")
            if row is ready:
                require(c["frames"] == sync["warmupFrames"], "incomplete warm-up")
            else:
                integers(c, "startLagMs")
                require(c["frames"] == step["frames"] and c["clientTick"] > ready[actor]["clientTick"]
                        and c["startLagMs"] == c["startedMs"] - row["releaseMs"] >= 0, "bad sampling window")
        for kind in ("Tick", "Ms"):
            require(row["completed" + kind] == max(row[a]["reply" + kind] for a in ACTORS), "unconfirmed completion")
    common = min(sample[a]["endedMs"] for a in ACTORS) - max(sample[a]["startedMs"] for a in ACTORS)
    require(common == sample["signedOverlapMs"], "wrong signed overlap")
    if result is None:
        require(common <= 0, "unexpected overlap on refusal")
        return sync
    server = result["server"]
    stage = result["stages"]["frames"]
    require(server["dispatchedTick"] == ready["dispatchedTick"] and stage["dispatchedTick"] == sample["dispatchedTick"]
            and server["completedTick"] == stage["completedTick"] == sample["completedTick"]
            and server["overlapMs"] == common > 0, "sample disagrees with reported timing")
    for actor in ACTORS:
        client = stage[actor]["client"]
        integers(client, *SAMPLE, "releaseMs")
        require(client.get("framePhase") == "frames" and client.get("clock") == "RenderTickEvent.END interval"
                and client["releaseMs"] == sample["releaseMs"] and stage[actor]["server"]["tick"] == sample[actor]["replyTick"]
                and all(client[k] == sample[actor][k] for k in SAMPLE), "measurement disagrees with receipt")
    return sync
