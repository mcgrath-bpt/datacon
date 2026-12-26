"""Run adverse cases against the same SQL/GX path as the local delivery proof."""

from copy import deepcopy
import sys

from local_pipeline import extract, warehouse


def main(name):
    proof = {"checks": {}}
    rows = extract(name, proof)
    for label, inputs, outcome, rule in (
        ("empty", [], "NO_DATA", None),
        ("mixed", [dict(rows[0], snapshot_id="other"), *rows[1:]], "FAIL", None),
        ("duplicate", [rows[1], *rows[1:]], "FAIL", "uniqueGrain"),
        ("null", [dict(rows[0], brand=None), *rows[1:]], "FAIL", "brand.required"),
        ("short", rows[:-1], "FAIL", "reconciliation"),
    ):
        case = deepcopy(proof)
        if warehouse(inputs, case) != outcome or (rule and case["checks"][rule]["outcome"] != "FAIL"):
            raise RuntimeError(f"Unexpected result for {label}")
        print(label, outcome)


if __name__ == "__main__":
    main(sys.argv[1])
