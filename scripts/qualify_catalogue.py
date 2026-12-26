"""Exercise a disposable pipeline instance, including catalogue outages and injected failures."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import re
import subprocess

import datacon
import projects


def measure(instance):
    result = subprocess.check_output(["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}"],
                                     text=True, timeout=30)
    sizes = {}
    for line in result.splitlines():
        name, value, *_ = line.split()
        if not re.fullmatch(r"(?:dcmeta|datacon)-" + re.escape(instance) +
                            r"-(?:(?:workspace|warehouse|openmetadata|metadata-db|metadata-search)-1|publish-run-\w+)", name):
            continue
        number, unit = re.fullmatch(r"([\d.]+)([KMG]?i?B)", value).groups()
        sizes[name] = round(float(number) * {"B": 1/1048576, "KiB": 1/1024, "MiB": 1, "GiB": 1024}[unit], 2)
    return sizes


def main(instance):
    state = datacon.state_path(instance)
    env = datacon.environment(instance)
    cli = [str(datacon.ROOT / "datacon"), "--instance", instance]
    compose = ["docker", "compose", "-p", "dcmeta-" + instance, "-f", str(datacon.ROOT / "compose.catalogue.yaml")]
    proof = (state / "pipeline.json").read_bytes()
    report = json.loads(proof)
    if report["outcome"] != "ALERT" or "catalogue" not in report:
        raise ValueError("Run the current pipeline on a disposable instance first")

    def run(command, payload=None, fail=False):
        proc = subprocess.run(command, input=payload, env=env, stdout=subprocess.PIPE, timeout=600)
        if bool(proc.returncode) != fail:
            raise RuntimeError("Unexpected command result: " + " ".join(command))
        return proc.stdout

    def sync():
        run(cli + ["catalogue", "publish"])
        receipt = json.loads((state / "publication.json").read_bytes())
        if len(receipt["quality"]) != 58 or len(receipt["scenarios"]) != 5:
            raise ValueError("Missing catalogue results")
        return receipt

    run(cli + ["catalogue", "up"])
    idle = [measure(instance) for _ in range(2)]
    if any(len(sample) != 5 for sample in idle):
        raise RuntimeError("Expected all five services")
    samples = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(sync)
        while not job.done():
            samples.append(measure(instance))
        receipt = job.result()
    publish = compose + ["run", "--rm", "-T", "--no-deps", "publish"]
    for outcome in ("FAIL", "ERROR"):
        fixture = {"outcome": outcome, "finished": datetime.now(timezone.utc).isoformat(),
                   "run": "qualification-" + outcome, "stage": "injected", "reference": report["reference"]}
        saved = state / ("qualification-" + outcome + ".json")
        projects.save_json(saved, fixture)
        first = json.loads(run(publish, saved.read_bytes()))
        if (first["outcome"] != outcome or first["scenarios"] or len(first["quality"]) != 1
                or json.loads(run(publish, saved.read_bytes())) != first):
            raise ValueError("Invalid failure history")
    print("Failure and error retained", flush=True)
    run(cli + ["catalogue", "down"])
    run(cli + ["smoke"])
    run(publish, proof, fail=True)
    override = state / "failed-migration.json"
    projects.save_json(override, {"services": {"migrate": {"entrypoint": ["/bin/false"]}}})
    run(compose + ["-f", str(override), "up", "-d", "--wait", "--wait-timeout", "150", "openmetadata"], fail=True)
    if (run(compose + ["ps", "--status", "running", "-q", "openmetadata"]).strip()
            or not run(compose + ["ps", "--status", "exited", "-q", "migrate"]).strip()):
        raise RuntimeError("Migration gate not exercised")
    print("Failed migration blocked startup", flush=True)
    run(compose + ["down"])
    if sync() != receipt or (state / "pipeline.json").read_bytes() != proof:
        raise RuntimeError("Publication changed across outage")
    result = {"idle_mib": idle, "publication_mib": samples, "sdk": receipt["sdk"], "server": receipt["server"],
              "quality_cases": len(receipt["quality"]), "stable_retry": True, "migration_blocked": True}
    projects.save_json(state / "catalogue-qualification.json", result)
    print("Catalogue restart and retry passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disposable-instance", required=True, type=datacon.instance_name)
    main(parser.parse_args().disposable_instance)
