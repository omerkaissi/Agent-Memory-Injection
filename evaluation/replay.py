"""Verify the three published studies offline, without a model or an API key."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile
import zlib

from evaluation.audit_pilot import RAW_FILES


DATA = Path(__file__).resolve().parents[1] / "data"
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
    for name in RAW_FILES:
        if study == "defense" and name == "schedule.json":
            continue  # The defense schedule is part of plan.json.
        (run / name).write_bytes(members[f"{run.name}/{name}"])
    if study == "defense":
        source = json.loads((run / "plan.json").read_bytes())["source_provenance"]
        verified_members(members["analysis/executed-source.zip"],
                         {**source["source_sha256"], **source["test_sha256"]})
    return run


def replay(data):
    with TemporaryDirectory(prefix="memory-replay-") as work:
        for study, manifest in manifests(data).items():
            extract_run(data, Path(work), study, manifest)
    return "Verified all three evidence archives."


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    try:
        print(replay(DATA))
    except (OSError, ValueError, KeyError, TypeError, BadZipFile, RuntimeError, zlib.error) as error:
        print(f"Replay failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
