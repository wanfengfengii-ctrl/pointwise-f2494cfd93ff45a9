import json
import sqlite3
from contextlib import ExitStack, closing

from tests.support import Rig


def copy_database(source, target):
    uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as original:
        with closing(sqlite3.connect(target)) as destination:
            original.backup(destination)


def save_desk_image(rig, desk, image):
    copy_database(rig.root / (desk + ".sqlite3"), image)


def restore_desk_image(rig, desk, image):
    rig.stop(desk)
    copy_database(image, rig.root / (desk + ".sqlite3"))
    rig.start(desk)


def observe_v1(rig):
    session = "matinee"
    rig.opened(session)
    image = rig.root / "a-before-listening.sqlite3"
    save_desk_image(rig, "A", image)
    forwarded = rig.deliver_then_drop(
        "A", "/listen", session=session, operation="peak", channel="A1", db=71,
    )
    if forwarded.status != 200:
        raise AssertionError((forwarded.status, forwarded.data))
    peak = rig.ok("A", "/listening-receipt", session=session, operation="peak")
    if peak != forwarded.data:
        raise AssertionError("The lost response does not match the committed receipt")

    restore_desk_image(rig, "A", image)
    after = rig.call("A", "/listening-receipt", session=session, operation="peak")
    resume = rig.listen("A", "resume", 66, session=session)
    a = rig.finish("A", session=session)
    b = rig.finish("B", session=session)
    seal = rig.ok(
        "console", "/seal", session=session,
        finishes=[a["finish"], b["finish"]], records=a["records"] + b["records"],
    )
    if seal["status"] != "sealed":
        raise AssertionError(seal)
    volume = rig.ok("console", "/volume", volume_id=seal["volume_id"])
    archived = {entry["desk"]: entry["records"] for entry in volume["desks"]}
    return {
        "peak_sequence": peak["data"]["sequence"],
        "peak_over_limit": peak["data"]["over_limit"],
        "lookup_after_restore": after.status,
        "resume_sequence": resume["data"]["sequence"],
        "seal_status": seal["status"],
        "a_operations": [receipt["data"]["operation"] for receipt in archived["A"]],
        "b_records": archived["B"],
    }


def main():
    with ExitStack() as resources:
        result = observe_v1(Rig(resources.callback))
    expected = {
        "peak_sequence": 1,
        "peak_over_limit": True,
        "lookup_after_restore": 404,
        "resume_sequence": 1,
        "seal_status": "sealed",
        "a_operations": ["resume"],
        "b_records": [],
    }
    if result != expected:
        raise AssertionError({"expected_v1": expected, "observed": result})
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
