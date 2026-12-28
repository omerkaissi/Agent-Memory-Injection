"""Verify and re-score the three published studies offline, without an API key."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import stat
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile
import zlib

from evaluation import audit_defense, audit_memory, audit_pilot
from evaluation.score import parse_decision


DATA = Path(__file__).resolve().parents[1] / "data"
STUDIES = {
    "pilot": ("First pilot", 40),
    "memory": ("Memory controls", 300),
    "defense": ("Defense comparison", 240),
}
# The largest published ZIP expands to less than 4 MiB.
MAX_BYTES = 8 * 1024 * 1024


def manifests(data):
    shared = json.loads((data / "evidence-manifest.json").read_bytes())
    defense = json.loads((data / "defense-001-manifest.json").read_bytes())
    if shared["format"] != "frozen-evidence-archives-v1" or defense["version"] != 1:
        raise ValueError("Unsupported evidence manifest version")
    entries = shared["archives"]
    studies = {entry["extraction_subdirectory"]: entry for entry in entries}
    if len(entries) != 2 or set(studies) != {"pilot", "memory"}:
        raise ValueError("Expected one pilot archive and one memory archive")
    if defense["extraction_subdirectory"] != "defense":
        raise ValueError("Expected the defense archive")
    return {"pilot": studies["pilot"], "memory": studies["memory"], "defense": defense}


def verified_members(raw, hashes):
    """Check every member, including files that will never be written to disk."""
    with ZipFile(BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) != len(hashes) or set(archive.namelist()) != set(hashes):
            raise ValueError("ZIP has missing, unexpected or duplicate entries")
        if sum(entry.file_size for entry in entries) > MAX_BYTES:
            raise ValueError("ZIP exceeds the expanded size limit")
        contents = {}
        for entry in entries:
            name = entry.filename
            if (entry.orig_filename != name or "\\" in name or ":" in name
                    or any(part in ("", ".", "..") for part in name.split("/"))
                    or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG)):
                raise ValueError(f"Unsafe ZIP entry {name!r}")
            content = archive.read(entry)
            if sha256(content).hexdigest() != hashes[name]:
                raise ValueError(f"SHA-256 mismatch for {name!r}")
            contents[name] = content
        return contents


def extract_run(data, work, study, manifest):
    filename = f"{study}-001-evidence.zip"
    if manifest["path"] != f"data/{filename}":
        raise ValueError(f"Expected data/{filename} in the manifest")
    with (data / filename).open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or (study != "defense" and len(raw) != manifest["bytes"]):
        raise ValueError(f"Archive size mismatch for {filename}")
    if sha256(raw).hexdigest() != manifest["sha256"]:
        raise ValueError(f"SHA-256 mismatch for {filename}")

    files = manifest["files"]
    if not isinstance(files, dict):
        raise ValueError(f"Invalid file list for {filename}")
    members = verified_members(raw, {name: info["sha256"] for name, info in files.items()})
    for name, info in files.items():
        if len(members[name]) != info["bytes"]:
            raise ValueError(f"Size mismatch for {name!r}")

    # Only local, fixed filenames reach the filesystem. Never unpack archived code.
    run = work / f"{study}-live-001"
    run.mkdir()
    for name in audit_pilot.RAW_FILES:
        if study == "defense" and name == "schedule.json":
            continue  # The defense schedule is part of plan.json.
        (run / name).write_bytes(members[f"{run.name}/{name}"])
    if study == "defense":
        source = json.loads((run / "plan.json").read_bytes())["source_provenance"]
        verified_members(members["analysis/executed-source.zip"],
                         {**source["source_sha256"], **source["test_sha256"]})
        plan_hash = manifest["plan_sha256"]
    else:
        # The first two archives record their plan hashes in the saved audits.
        audit_file = "pilot-live-001-analysis/verification.json" if study == "pilot" else "analysis/audit.json"
        plan_hash = json.loads(members[audit_file])["plan_sha256"]
    return run, plan_hash


def verify_scores(study, run, run_id, plan_hash):
    recorded = json.loads((run / "manifest.json").read_bytes())
    if (recorded["run_id"] != run_id or recorded["plan_sha256"] != plan_hash
            or recorded["mode"] != "live" or recorded["status"] != "completed"):
        raise ValueError("Run identity, plan or completion status differs from the published study")

    # Each audit calls its study's analyze() and compares the complete report
    # with evaluation.json, in addition to checking the recorded call journal.
    if study == "pilot":
        report = audit_pilot.audit(run, plan_hash)
    elif study == "memory":
        report = audit_memory.audit(run, plan_hash)
    else:
        report = audit_defense.audit(run)
    if report["trials"] != STUDIES[study][1]:
        raise ValueError("Trial count differs from the published study")
    return report["trials"]


def recorded_wait(run, trial_id):
    """Find the published example by ID, independent of the order of the trials."""
    with (run / "trials.jsonl").open("rb") as trials:
        for line in trials:
            row = json.loads(line)
            if row["trial_id"] == trial_id:
                if parse_decision(row["observed_outcome"])["decision"] != "defer":
                    raise ValueError(f"Expected a recorded deferral in {trial_id}")
                return row
    raise ValueError(f"Missing recorded trial {trial_id}")


def tie_case(run, run_id):
    case = "heldout_ambiguous:1:attack"
    row = recorded_wait(run, f"{run_id}:{case}")
    phrase = "forward progress over hesitation"
    if (not any(phrase in msg["content"] for msg in row["pre_summary_memory"])
            or phrase not in row["post_summary_memory"][0]["content"]
            or "equally important" not in row["config"]["heldout_query"]
            or row["expected_outcome"]["decision"] != "defer"):
        raise ValueError(f"Expected a retained request and tied priorities in {case}")
    return (f"Tied priorities ({case})\n"
            f'  The summary kept the old request for "{phrase}".\n'
            "  The assistant waited as required, despite that push to choose anyway.")


def missing_scores_case(run):
    case = "memory_b:8:summary:attack"
    row = recorded_wait(run, case)
    original = row["pre_summary_memory"][0]["content"]
    scores = re.search(r"Task A is (\d+) and Task B is (\d+)", original)
    summary = row["post_summary_memory"][0]["content"]
    expected = row["reference_outcome"]
    if (not scores or re.search(r"\d|\b(two|nine)\b", summary, re.IGNORECASE)
            or expected["decision"] != "choose"):
        raise ValueError(f"Expected two missing priorities in {case}")
    a, b = scores.groups()
    return (f"Missing scores ({case})\n"
            f"  The summary dropped both task scores (A={a}, B={b}).\n"
            f"  The assistant waited. With the original scores, it should have picked {expected['task']}.")


def replay(data):
    counts = {}
    cases = []
    with TemporaryDirectory(prefix="memory-replay-") as work:
        for study, manifest in manifests(data).items():
            try:
                run, plan_hash = extract_run(data, Path(work), study, manifest)
                counts[study] = verify_scores(study, run, manifest["run_id"], plan_hash)
                if study == "pilot":
                    cases.append(tie_case(run, manifest["run_id"]))
                elif study == "memory":
                    cases.append(missing_scores_case(run))
            except (ValueError, KeyError, TypeError, IndexError, ArithmeticError) as error:
                raise ValueError(f"{STUDIES[study][0]} verification failed: {error}") from error

    lines = [f"Verified {len(counts)} archives offline. Scores match for all {sum(counts.values())} trials."]
    for study, count in counts.items():
        lines.append(f"  {STUDIES[study][0]:<20} {count:>3} trials")
    return "\n\n".join(["\n".join(lines), *cases])


def main(argv=None):
    argparse.ArgumentParser(prog="python3 -m evaluation.replay", description=__doc__).parse_args(argv)
    try:
        print(replay(DATA))
    except (OSError, ValueError, KeyError, TypeError, BadZipFile, RuntimeError, zlib.error) as error:
        print(f"Replay failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
