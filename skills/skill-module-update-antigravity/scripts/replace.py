#!/usr/bin/env python3
"""Execute Antigravity replacement operations from a JSON payload."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from staging import CURL_TIMEOUT_SECONDS
from staging import INSTALL_BASES
from staging import MAX_REDIRECTS
from staging import OFFICIAL_HOSTS
from staging import REDIRECT_CODES
from staging import SHA256_PATTERN
from staging import VERSION_PATTERN
from staging import download_archive
from staging import extract_asar_icon
from staging import finalize_hub
from staging import finalize_ide
from staging import find_contained_sandbox
from staging import is_contained_regular
from staging import validate_install_root
from staging import validate_url_host
from staging import validate_version
from staging import verify_sha256


__all__ = [
    "CURL_TIMEOUT_SECONDS",
    "INSTALL_BASES",
    "MAX_REDIRECTS",
    "OFFICIAL_HOSTS",
    "REDIRECT_CODES",
    "SHA256_PATTERN",
    "VERSION_PATTERN",
    "download_archive",
    "extract_asar_icon",
    "finalize_hub",
    "finalize_ide",
    "find_contained_sandbox",
    "is_contained_regular",
    "stage_product",
    "validate_install_root",
    "validate_url_host",
    "validate_version",
    "verify_sha256",
]


def parse_args() -> argparse.Namespace:
    """Parse command line arguments for the replace module."""
    parser = argparse.ArgumentParser(
        description="Execute Antigravity binary replacement."
    )
    parser.add_argument(
        "--payload",
        help="JSON payload string or path to JSON file.",
        default=None,
    )
    return parser.parse_args()


def load_payload(payload_input: str | None) -> dict:
    """Load JSON payload from argument string, file path, or stdin."""
    if not payload_input:
        return json.load(sys.stdin)
    stripped = payload_input.strip()
    if not stripped.startswith("{"):
        path = Path(payload_input)
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    return json.loads(payload_input)


def find_root_pids(process_pattern: str) -> list[int]:
    """Return the PIDs of process_pattern whose parent is another program."""
    out = subprocess.check_output(["ps", "-eo", "pid,ppid,args"], text=True)
    candidates = []
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3 or parts[2].split(None, 1)[0] != process_pattern:
            continue
        try:
            candidates.append((int(parts[0]), int(parts[1])))
        except ValueError:
            continue
    candidate_pids = {pid for pid, _ in candidates}
    return [pid for pid, ppid in candidates if ppid not in candidate_pids]


def signal_pid(pid: int, sig: int) -> bool:
    """Send sig to pid and return False when the process no longer exists."""
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        return False
    return True


def wait_for_exit(pids: list[int], timeout: float) -> None:
    """Poll until every PID has exited or timeout seconds have passed."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not any(signal_pid(pid, 0) for pid in pids):
            return
        time.sleep(0.5)


def stop_main_pid(process_pattern: str) -> None:
    """Stop main PID identified from `ps -eo pid,ppid,args`."""
    roots = find_root_pids(process_pattern)
    if not roots:
        return
    for pid in roots:
        signal_pid(pid, signal.SIGTERM)
    wait_for_exit(roots, 5)
    for pid in roots:
        if signal_pid(pid, 0):
            signal_pid(pid, signal.SIGKILL)


def stage_product(
    url: str, install_root: Path, sha256: str | None = None
) -> Path:
    """Download and extract one product into a sibling staging directory."""
    validate_url_host(url)
    staging_dir = install_root.parent / f".{install_root.name}.staging"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)

    tar_path = staging_dir / "product.tar.gz"
    extract_dir = staging_dir / "tree"
    extract_dir.mkdir(parents=True, exist_ok=True)

    try:
        download_archive(url, tar_path)
        if sha256:
            verify_sha256(tar_path, sha256)
        subprocess.check_call(
            [
                "tar",
                "-xzf",
                str(tar_path),
                "-C",
                str(extract_dir),
                "--strip-components=1",
            ]
        )
    except BaseException:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    return staging_dir


def commit_product(
    product: str,
    staging_dir: Path,
    install_root: Path,
    old_version: str,
    extract_hub_icon: bool,
) -> str | None:
    """Stop processes, back up the live root, and deploy the staged tree."""
    validate_version(old_version)
    executable = "antigravity-ide" if product == "ide" else "antigravity"
    stop_main_pid(str(install_root / executable))

    backup_dir = backup_live_root(install_root, old_version)
    try:
        shutil.move(str(staging_dir / "tree"), str(install_root))
    except Exception:
        shutil.rmtree(install_root, ignore_errors=True)
        if backup_dir is not None:
            backup_dir.rename(install_root)
        raise
    shutil.rmtree(staging_dir, ignore_errors=True)

    if product == "ide":
        finalize_ide(install_root)
    elif product == "hub":
        finalize_hub(install_root, extract_hub_icon)
    return str(backup_dir) if backup_dir is not None else None


def backup_live_root(install_root: Path, old_version: str) -> Path | None:
    """Rename the live root to its versioned backup, or return None."""
    if not install_root.exists():
        return None
    backup_dir = install_root.parent / f"{install_root.name}.bak.{old_version}"
    if backup_dir.parent != install_root.parent:
        raise ValueError(f"Backup path escapes parent: {backup_dir}")
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    install_root.rename(backup_dir)
    return backup_dir


def replace_product(
    product: str,
    url: str,
    install_root: Path,
    old_version: str,
    extract_hub_icon: bool,
    sha256: str | None = None,
) -> str | None:
    """Stage and commit one product tree."""
    staging_dir = stage_product(url, install_root, sha256)
    return commit_product(
        product, staging_dir, install_root, old_version, extract_hub_icon
    )


def build_jobs(payload: dict) -> list[dict]:
    """Validate every requested product before any filesystem change."""
    products = payload.get("products", [])
    jobs = []
    for product in ("ide", "hub"):
        url = payload.get(f"{product}_url")
        if product not in products or not url:
            continue
        validate_url_host(url)
        sha256 = payload.get(f"{product}_sha256")
        if sha256 and not SHA256_PATTERN.match(sha256):
            raise ValueError(f"Invalid {product}_sha256")
        jobs.append(
            {
                "product": product,
                "url": url,
                "root": validate_install_root(payload.get(f"{product}_root")),
                "old_version": validate_version(
                    payload.get(f"old_{product}_version", "unknown")
                ),
                "sha256": sha256,
                "extract_hub_icon": product == "hub"
                and bool(payload.get("extract_hub_icon")),
            }
        )
    return jobs


def main() -> int:
    """Execute replace operations and print AntigravityResult JSON."""
    args = parse_args()
    try:
        payload = load_payload(args.payload)
    except Exception as err:
        json.dump(
            {
                "ok": False,
                "error": f"Failed to load payload: {err}",
                "op": "replace",
                "probe": {},
                "backups": [],
            },
            sys.stdout,
            indent=2,
        )
        sys.stdout.write("\n")
        return 1

    backups = []
    staged_jobs = []

    try:
        jobs = build_jobs(payload)
        for job in jobs:
            staged_jobs.append(
                (job, stage_product(job["url"], job["root"], job["sha256"]))
            )
        for job, staging_dir in staged_jobs:
            backup_path = commit_product(
                job["product"],
                staging_dir,
                job["root"],
                job["old_version"],
                job["extract_hub_icon"],
            )
            if backup_path:
                backups.append(backup_path)

        result = {
            "ok": True,
            "error": None,
            "op": "replace",
            "probe": payload.get("probe", {}),
            "backups": backups,
        }
        json.dump(result, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    except Exception as err:
        for _, staging_dir in staged_jobs:
            shutil.rmtree(staging_dir, ignore_errors=True)
        result = {
            "ok": False,
            "error": str(err),
            "op": "replace",
            "probe": payload.get("probe", {}),
            "backups": backups,
        }
        json.dump(result, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
