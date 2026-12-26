"""Exercise rejection cases on the real SQL/GX path after a successful proof."""

from copy import deepcopy
import sys
import uuid
import io
import json
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

import local_pipeline as pipeline


def main(name):
    proof = {}
    rows = pipeline.extract(name, proof)
    s2 = rows["S02"]
    for label, code, inputs, outcome, rule in (
        ("empty", "S02", [], "NO_DATA", None),
        ("mixed", "S02", [dict(s2[0], snapshot_id="other"), *s2[1:]], "FAIL", None),
        ("duplicate", "S02", [s2[1], *s2[1:]], "FAIL", "uniqueGrain"),
        ("null", "S02", [dict(s2[0], brand=None), *s2[1:]], "FAIL", "brand.required"),
        ("short", "S02", s2[:-1], "FAIL", "reconciliation"),
        ("orphan", "S01", [dict(rows["S01"][0], activity_key="missing"), *rows["S01"][1:]], "FAIL", None),
        ("range", "S04", [dict(rows["S04"][0], duration_minutes=-1), *rows["S04"][1:]],
         "FAIL", "duration_minutes.minimum"),
    ):
        case = deepcopy(proof)
        actual = pipeline.warehouse({**rows, code: inputs}, case)
        checks = case["scenarios"][code]["checks"]
        if actual != outcome or (rule and checks[rule]["outcome"] != "FAIL"):
            raise RuntimeError(f"Unexpected result for {label}")
        if label == "orphan" and case["unmatched_engagements"] != 1:
            raise RuntimeError("Relationship check did not identify one orphan")
        print(label, outcome)

    late = deepcopy(proof)
    late["scenarios"]["S05"]["expected_measures"][-1] += 1
    if pipeline.warehouse(rows, late) != "FAIL" or late["stage"] != "S05.reconciliation":
        raise RuntimeError("Incorrect campaign total passed")
    print("campaign total FAIL")

    output = io.StringIO()
    with patch.object(pipeline, "checkpoint", side_effect=RuntimeError("validator unavailable")):
        with redirect_stdout(output), redirect_stderr(io.StringIO()):
            status = pipeline.main(name)
    receipt = json.loads(output.getvalue())
    if status != 1 or receipt["outcome"] != "ERROR" or receipt["stage"] != "S01.checkpoint":
        raise RuntimeError("Unexpected validator failure handling")
    print("validator ERROR")
    verify_rollback(proof, rows)


def verify_rollback(proof, rows):
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import ProgrammingError
    from toolchain_smoke import database_url

    wrong_order = deepcopy(proof["scenarios"]["S02"])
    model = wrong_order["semantic"]
    model["columns"] = dict(reversed(model["columns"].items()))
    if (pipeline.checkpoint(database_url(), "workspace." + model["table"], wrong_order)
            or wrong_order["checks"]["properties"]["outcome"] != "FAIL"):
        raise RuntimeError("Incorrect column order passed")
    print("column order FAIL")

    # Leave S05 pointing at the existing target so the final rename conflicts.
    conflicting = deepcopy(proof)
    prefix = "rollback_" + uuid.uuid4().hex
    for code, case in conflicting["scenarios"].items():
        if code != "S05":
            case["semantic"]["table"] = prefix + code.lower()
    engine = create_engine(database_url())
    try:
        with engine.connect() as conn:
            for n, d, expected in ((0, 0, "NO_DATA"), (1, 100, "PASS"), (2, 100, "PASS"),
                                   (3, 100, "ALERT"), (2, 1, "FAIL")):
                rate = dict(numerator=n, denominator=d, threshold=0.02)
                if pipeline.database_rate(conn, rate) != expected:
                    raise RuntimeError("PostgreSQL threshold boundary failed")
            print("PostgreSQL rate boundaries passed")
            for case in proof["scenarios"].values():
                conn.execute(text(f'SELECT 1 FROM workspace."{case["semantic"]["table"]}" LIMIT 1'))
        try:
            pipeline.warehouse(rows, conflicting)
        except ProgrammingError as error:
            if error.orig.pgcode != "42P07" or conflicting["stage"] != "promotion":
                raise
        else:
            raise RuntimeError("Last-table collision did not block promotion")
        with engine.connect() as conn:
            names = conn.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='workspace'"))
            if any(name.startswith((prefix, "stage_")) for name in names):
                raise RuntimeError("Partial promotion or orphan staging table")
            for code, case in proof["scenarios"].items():
                actual = conn.execute(text(f'SELECT * FROM workspace."{case["semantic"]["table"]}"'))
                if sorted(map(pipeline.canonical, actual.mappings())) != sorted(map(pipeline.canonical, rows[code])):
                    raise RuntimeError("A published table changed")
    finally:
        engine.dispose()
    print("late collision rolled back, five published tables unchanged")


if __name__ == "__main__":
    main(sys.argv[1])
