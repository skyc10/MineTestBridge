"""Reconcile stock, slot deposits and host receipts without inferring the current live inventory."""
from collections import Counter

from evidence import check


def batch_totals(results, needed, deficit=0, *, phase=None, batches=None):
    """Validate a confirmed prefix. Expose a final issued-but-unconfirmed batch separately."""
    expected = list(needed)
    count = sum(needed.values())
    supplied = [0] * len(expected)
    if phase is None:
        batches = sum(key.startswith("stock") for key in results)
        check(batches > 0 and batches == sum(key.startswith("supply") for key in results), "Missing batch")
    else:
        steps = {s["id"]: s for s in phase.scenario["steps"]}
    issued = transferred = confirmed = slots = 0
    revision = -1
    for batch in range(1, batches + 1):
        suffix = str(batch) if batch < batches else ""
        if phase and "stock" + suffix not in results:
            break
        issue = results["stock" + suffix]
        stock = issue["server"]["fixture"]
        counts = stock["counts"]
        check(len(counts) == len(expected) and all(type(n) is int and n >= 0 for n in counts)
              and stock["issued"] == sum(counts) and stock["before"] == [0] * len(counts), "Invalid fixture count")
        if phase:
            amount = steps["stock" + suffix].get("batchItems", count)
            check(stock["issued"] == min(count - issued, amount)
                  and issue["client"]["authorized"] is True and stock["mode"] == "fixture"
                  and issue["instance"] == results["project"]["instance"], "Fixture demand or projection mismatch")
        issued += stock["issued"]
        check(all(a + b <= c for a, b, c in zip(supplied, counts, needed.values(), strict=True)),
              "Fixture exceeds material demand")
        if "batch" in stock:
            check(stock["batch"] == batch and stock["totalIssued"] == issued
                  and stock["remaining"] == count - issued, "Batch totals differ")
        if phase and "supply" + suffix not in results:
            break
        supply = results["supply" + suffix]
        server = supply["server"]
        client = supply["client"]
        manual = client.get("method") == "fillMaterial"
        if phase:
            check(steps["supply" + suffix].get("bySlot", False) == manual
                  and supply["instance"] == results["project"]["instance"], "Wrong deposit method or instance")
            check(type(client["containerRevision"]) is int and client["containerRevision"] > revision,
                  "Non-increasing inventory revision")
            check(client["unresolved"] == 0 and client["reconstructionUnavailable"] is False
                  and client.get("method", "replenishMaterials") in ("fillMaterial", "replenishMaterials")
                  and client["requested"] >= client["actualMoved"], "UNRESOLVED_TRANSFER")
            revision = client["containerRevision"]
        check(stock["issued"] == client["actualMoved"] == server["moved"]
              and counts == server["before"] and server["after"] == [0] * len(counts)
              and client["code"] in ("OK", "PARTIAL"), "Inventory reconciliation failed")
        supplied = [a + b for a, b in zip(supplied, counts, strict=True)]
        if manual:
            deposits = client["deposits"]
            check(stock["issuedSlots"] == deposits and len({r["slot"] for r in deposits}) == len(deposits)
                  and sum(r["count"] for r in deposits) == stock["issued"] and client["code"] == "OK"
                  and all(type(r["slot"]) is int and type(r["count"]) is int
                          and 0 <= r["slot"] < 36 and 1 <= r["count"] <= 64 for r in deposits),
                  "Unverified Qz slot transfers")
            if phase:
                check(client["requested"] == stock["issued"] and stock["slots"] == len(deposits),
                      "UNRESOLVED_SLOT_TRANSFER")
            totals = Counter()
            for row in deposits:
                totals[f"{row['item']}@{row['meta']}"] += row["count"]
            check(totals == Counter(dict(zip(expected, counts, strict=True))), "Deposit material mismatch")
            slots += len(deposits)
        if batches > 1 or "batch" in server:
            check(batch == stock["batch"] == server["batch"] and server["reconciled"] is True
                  and sum(supplied) == stock["totalIssued"] == server["totalMoved"]
                  and stock["remaining"] == server["remaining"] == count - sum(supplied), "Batch totals differ")
            check(issue["instance"] == supply["instance"] == results["project" if phase else "job"]["instance"],
                  "Batch for another projection")
        confirmed += 1
        transferred += server["moved"]
    if confirmed == batches:
        check(supplied == list(needed.values()) and client["code"] == ("PARTIAL" if deficit and not manual else "OK"),
              "Inventory does not match expected material demand")
    return {"confirmedBatches": confirmed, "plannedBatches": batches, "confirmedSlots": slots,
            "issued": issued, "confirmedTransferred": transferred, "issuedUnconfirmed": issued - transferred,
            "unissued": count - issued}
