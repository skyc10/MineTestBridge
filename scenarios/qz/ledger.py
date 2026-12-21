"""Reconcile stock, slot deposits and host receipts without inferring the current live inventory."""
from collections import Counter

from evidence import check

SOURCE_LIMIT = 36  # Qz Materials.MAX_SOURCES for the pinned beta3 host.


def describe_issue(stock):
    """Keep enough evidence to find bad source slots even on a legacy rejected page query."""
    rows = stock.get("issuedSlots")
    if not isinstance(rows, list):
        return None
    result = {"sourceLimit": SOURCE_LIMIT, "listedSlots": len(rows)}
    for key in ("inventorySlots", "freeSlots", "batch"):
        if type(stock.get(key)) is int:
            result[key] = stock[key]
    slots = [row["slot"] for row in rows if isinstance(row, dict) and type(row.get("slot")) is int]
    if slots:
        result.update(lowestSlot=min(slots), highestSlot=max(slots))
    result["outsideSourceWindow"] = [s for s in slots if not 0 <= s < SOURCE_LIMIT][:SOURCE_LIMIT]
    result["invalidCounts"] = sum(not isinstance(row, dict) or type(row.get("count")) is not int
                                  or not 1 <= row["count"] <= 64 for row in rows)
    return result


def check_slots(stock, client, expected, manual):
    """MTB checks both input pages. Only fillMaterial has individual deposit receipts."""
    rows = stock.get("issuedSlots")
    layout = any(k in stock for k in ("sourceLimit", "inventorySlots", "freeSlots"))
    if layout or "checkedSlots" in client or "pageSources" in client:
        check(layout and isinstance(rows, list) and all(type(stock[k]) is int for k in
              ("inventorySlots", "sourceLimit", "freeSlots", "slots"))
              and stock["sourceLimit"] == SOURCE_LIMIT
              and client.get("method") == ("fillMaterial" if manual else "replenishMaterials")
              and type(client["checkedSlots"]) is int and type(client["pageSources"]) is int
              and stock["slots"] == client["checkedSlots"] == len(rows)
              and len(rows) <= stock["freeSlots"] <= min(SOURCE_LIMIT, stock["inventorySlots"])
              and len(rows) <= client["pageSources"] <= min(SOURCE_LIMIT, stock["inventorySlots"]),
              "SOURCE_PAGE_MISMATCH")
    if manual:
        check(rows == client["deposits"] and isinstance(rows, list) and client["code"] == "OK",
              "Unverified Qz slot transfers")
    else:
        check("deposits" not in client, "UNEXPECTED_SLOT_DEPOSITS")
    if rows is None and not layout:
        # Older automatic receipts had no slot manifest. Do not invent slot-level coverage.
        return 0
    check(isinstance(rows, list) and len(rows) <= SOURCE_LIMIT
          and stock.get("slots", len(rows)) == len(rows)
          and all(type(r["slot"]) is int and type(r["count"]) is int and type(r["meta"]) is int
                  and 0 <= r["slot"] < min(SOURCE_LIMIT, stock.get("inventorySlots", SOURCE_LIMIT))
                  and 1 <= r["count"] <= 64 and 0 <= r["meta"] <= 15 for r in rows)
          and len({r["slot"] for r in rows}) == len(rows)
          and sum(r["count"] for r in rows) == stock["issued"], "INVALID_ISSUED_SLOTS")
    actual = Counter()
    for row in rows:
        actual[f"{row['item']}@{row['meta']}"] += row["count"]
    check(actual == Counter(dict(zip(expected, stock["counts"], strict=True))), "Deposit material mismatch")
    return len(rows) if layout else 0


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
    issued = transferred = confirmed = slots = checked_slots = 0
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
        checked_slots += check_slots(stock, client, expected, manual)
        if manual:
            deposits = client["deposits"]
            if phase:
                check(client["requested"] == stock["issued"] and stock["slots"] == len(deposits),
                      "UNRESOLVED_SLOT_TRANSFER")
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
            "checkedSourceSlots": checked_slots,
            "issued": issued, "confirmedTransferred": transferred, "issuedUnconfirmed": issued - transferred,
            "unissued": count - issued}
