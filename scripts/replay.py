"""Verify a complete manifest-v1 delivery and emit one deterministic input receipt."""

import argparse
import csv
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import sys

from contracts import unique_mapping


def sha(data):
    return hashlib.sha256(data).hexdigest()


def decode(data):
    return json.loads(data, object_pairs_hook=unique_mapping)


class ReplayError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ReplayError(message)


def timestamp(value):
    require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)", value),
            "Expected timestamp with UTC offset")
    return datetime.fromisoformat(value)


def registry_binding(directory):
    registry = {}
    for path in sorted(directory.glob("*.odcs.json")):
        require(path.is_file() and not path.is_symlink(), "Invalid registry file")
        data = path.read_bytes()
        name = path.name.removesuffix(".odcs.json")
        registry[name] = decode(data)
        if name == "source":
            source_hash = sha(data)
    require("source" in registry, "Missing source contract")
    source = registry["source"]
    binding = {"contract_id": source["id"], "contract_version": source["version"],
               "contract_sha256": source_hash}
    objects = {}
    for obj in source["schema"]:
        version, = [p["value"] for p in obj["customProperties"] if p["property"] == "sourceSchemaVersion"]
        columns = [p["name"] for p in obj["properties"]]
        require(columns and len(set(columns)) == len(columns) and obj["name"] not in objects,
                "Ambiguous source schema")
        objects[obj["name"]] = (version, columns)
    return binding, objects, sha(json.dumps(registry, sort_keys=True, separators=(",", ":")).encode())


def verify_csv(root, item, objects, used):
    key = item["key"]
    path = root / key
    require(key.endswith(".csv") and not Path(key).is_absolute() and Path(key).as_posix() == key
            and ".." not in Path(key).parts and "\\" not in key and path.resolve() == path
            and path.is_file() and key not in used, "Unsafe, duplicate or missing CSV key")
    used.add(key)
    require(item["format"] == "CSV" and item["encoding"] == "UTF-8" and item["delimiter"] == ","
            and item["header"] is True, "Unsupported CSV format")
    version, columns = objects[item["source_entity"]]
    require(item["schema_version"] == version and item["columns"] == columns, "Source schema mismatch")
    data = path.read_bytes()
    require(type(item["byte_count"]) is int and len(data) == item["byte_count"]
            and sha(data) == item["sha256"], "CSV fingerprint mismatch")
    rows = csv.reader(io.StringIO(data.decode("utf-8"), newline=""), strict=True)
    require(next(rows, None) == columns, "CSV header mismatch")
    count = 0
    for row in rows:
        require(len(row) == len(columns), "CSV width mismatch")
        count += 1
    require(type(item["row_count"]) is int and count == item["row_count"], "CSV row count mismatch")
    return count


def inspect_delivery(root, registry, expected, previous=None):
    """Validate all batches before returning any result. Never write into a delivery."""
    root = root.resolve(strict=True)
    require(root.is_dir() and type(expected) is int and 1 <= expected <= 999, "Invalid delivery root or batch count")
    binding, objects, fingerprint = registry_binding(registry)
    manifests = sorted(root.rglob("*.manifest.json"), key=lambda path: path.name)
    markers = set(root.rglob("*.ready.json"))
    require(len(manifests) == expected and len(markers) == expected, "Incomplete delivery")
    batches = []
    used = set()
    for index, path in enumerate(manifests, 1):
        batch = f"b{index:03}"
        ready = path.with_name(batch + ".ready.json")
        require(path.name == batch + ".manifest.json" and ready in markers, "Missing or duplicate batch")
        require(all(p.is_file() and p.resolve() == p for p in (path, ready)), "Invalid control file")
        data = path.read_bytes()
        manifest = decode(data)
        marker = ready.read_bytes()
        digest = sha(data)
        require(decode(marker) == {"batch_id": batch, "manifest_sha256": digest}, "Ready marker mismatch")
        require(manifest["batch_id"] == batch and manifest["manifest_version"] == "1.0", "Batch identity mismatch")
        require(manifest["load_mode"] == ("bootstrap" if index == 1 else "incremental"), "Unexpected load mode")
        require(all(manifest[k] == v for k, v in binding.items()), "Source contract binding mismatch")
        if index == 1:
            release = manifest["release_id"]
            require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", release), "Invalid release ID")
        require(manifest["release_id"] == release, "Mixed delivery releases")
        cutoff = timestamp(manifest["as_of"])
        require(timestamp(manifest["available_at"]) <= cutoff, "Delivery arrived after cutoff")
        require(not batches or timestamp(batches[-1]["as_of"]) < cutoff, "Non-increasing cutoff")
        files = manifest["files"]
        require(isinstance(files, list) and files, "Missing files")
        count = sum(verify_csv(root, item, objects, used) for item in files)
        batches.append({"batch_id": batch, "manifest_sha256": digest, "ready_sha256": sha(marker),
                        "as_of": manifest["as_of"], "available_at": manifest["available_at"],
                        "files": len(files), "rows": count})
    receipt = {"version": 1, "release_id": release, **binding, "registry_sha256": fingerprint, "batches": batches}
    if previous is not None:
        require(json.dumps(receipt, sort_keys=True) == json.dumps(previous, sort_keys=True),
                "Replay differs from trusted receipt")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("registry", type=Path)
    parser.add_argument("--expected", type=int, required=True)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    try:
        prior = decode(args.previous.read_bytes()) if args.previous else None
        require(not args.previous or isinstance(prior, dict), "Invalid receipt")
        receipt = inspect_delivery(args.root, args.registry, args.expected, prior)
    except (OSError, ValueError, KeyError, TypeError, csv.Error, AttributeError) as error:
        # Never echo delivery data, filesystem paths or arbitrary upstream errors.
        reason = str(error) if isinstance(error, ReplayError) else "invalid delivery or receipt"
        print("Replay check failed: " + reason, file=sys.stderr)
        return 1
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
