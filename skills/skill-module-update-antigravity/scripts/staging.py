"""Download, verification, and finalize helpers for Antigravity updates."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import urllib.parse
from pathlib import Path


OFFICIAL_HOSTS = frozenset(
    {"storage.googleapis.com", "dl.google.com", "edgedl.me.gvt1.com"}
)
REDIRECT_CODES = frozenset({"301", "302", "303", "307", "308"})
MAX_REDIRECTS = 5
CURL_TIMEOUT_SECONDS = 900
VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")
# Allowed install base directories and the minimum path depth below each.
INSTALL_BASES = {"home": 2, "/opt": 1}


def validate_url_host(url: str) -> None:
    """Ensure downloaded URL host is within official allowed hosts."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(f"Scheme must be https, got {parsed.scheme}")
    hostname = (parsed.hostname or "").lower()
    if hostname not in OFFICIAL_HOSTS:
        raise ValueError(
            f"Host {parsed.hostname} is not in official hosts: "
            f"{sorted(OFFICIAL_HOSTS)}"
        )


def validate_version(version: str) -> str:
    """Reject version strings that could escape the backup directory."""
    if not isinstance(version, str) or not VERSION_PATTERN.match(version):
        raise ValueError(f"Invalid version string: {version!r}")
    if ".." in version:
        raise ValueError(f"Invalid version string: {version!r}")
    return version


def validate_install_root(raw_root_path: str | None) -> Path:
    """Resolve an install root and require it under an allowed base."""
    if not raw_root_path or not isinstance(raw_root_path, str):
        raise ValueError("Install root is required")
    root = Path(os.path.expanduser(raw_root_path)).resolve()
    bases = {
        Path.home().resolve(): INSTALL_BASES["home"],
        Path("/opt"): INSTALL_BASES["/opt"],
    }
    for base, min_depth in bases.items():
        if (
            root.is_relative_to(base)
            and len(root.relative_to(base).parts) >= min_depth
        ):
            return root
    raise ValueError(f"Install root {root} is outside allowed locations")


def verify_sha256(path: Path, expected: str) -> None:
    """Raise ValueError when the file digest differs from expected."""
    if not SHA256_PATTERN.match(expected):
        raise ValueError("Expected sha256 must be 64 hex characters")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected.lower():
        raise ValueError(f"sha256 mismatch for {path.name}")


def download_archive(url: str, dest: Path) -> None:
    """Download url, validating every redirect hop against the allow-list."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        validate_url_host(current)
        out = subprocess.check_output(
            [
                "curl",
                "-sS",
                "--proto",
                "=https",
                "--max-redirs",
                "0",
                "--max-time",
                str(CURL_TIMEOUT_SECONDS),
                "-o",
                str(dest),
                "-w",
                "%{http_code} %{redirect_url}",
                current,
            ],
            text=True,
        )
        code, _, location = out.strip().partition(" ")
        if code.startswith("2"):
            return
        if code in REDIRECT_CODES and location:
            current = location
            continue
        raise RuntimeError(f"Download failed with HTTP {code}: {current}")
    raise RuntimeError(f"Too many redirects while fetching {url}")


def is_contained_regular(path: Path, root: Path) -> bool:
    """Return True when path is not a symlink and resolves inside root."""
    if path.is_symlink():
        return False
    return path.resolve().is_relative_to(root.resolve())


def extract_asar_icon(asar_path: Path, dest: Path) -> bool:
    """Write icon.png from an asar archive to dest."""
    try:
        with asar_path.open("rb") as handle:
            header_bytes = handle.read(4)
            if len(header_bytes) < 4:
                return False
            raw_size = handle.read(4)
            if len(raw_size) < 4:
                return False
            header_size = struct.unpack("<I", raw_size)[0]
            handle.read(4)
            json_bytes = handle.read(4)
            if len(json_bytes) < 4:
                return False
            json_size = struct.unpack("<I", json_bytes)[0]
            header = json.loads(handle.read(json_size).decode("utf-8"))
            icon = header.get("files", {}).get("icon.png")
            if not icon:
                return False
            handle.seek(8 + header_size + int(icon["offset"]))
            dest.write_bytes(handle.read(int(icon["size"])))
        return True
    except Exception:
        return False


def find_contained_sandbox(install_root: Path) -> Path | None:
    """Return chrome-sandbox when it is a regular file inside install_root."""
    sandbox = install_root / "chrome-sandbox"
    if sandbox.is_file() and is_contained_regular(sandbox, install_root):
        return sandbox
    return None


def finalize_ide(install_root: Path) -> None:
    """Restore the IDE desktop icon and the setuid chrome-sandbox."""
    code_icon = install_root / "resources/app/resources/linux/code.png"
    antigravity_icon = (
        install_root / "resources/app/resources/linux/antigravity.png"
    )
    if (
        code_icon.is_file()
        and is_contained_regular(code_icon, install_root)
        and not antigravity_icon.is_symlink()
        and not antigravity_icon.exists()
        and is_contained_regular(antigravity_icon, install_root)
    ):
        shutil.copy2(code_icon, antigravity_icon)

    sandbox = find_contained_sandbox(install_root)
    if sandbox is None:
        return
    # The Electron sandbox requires the 4755 or 755 mode of the old install.
    try:
        os.chmod(sandbox, 0o4755)  # NOSONAR
    except PermissionError:
        os.chmod(sandbox, 0o755)  # NOSONAR


def finalize_hub(install_root: Path, extract_hub_icon: bool) -> None:
    """Restore the hub desktop icon and the 755 mode of chrome-sandbox."""
    if extract_hub_icon:
        asar = install_root / "resources/app.asar"
        icon = install_root / "resources/icon.png"
        if asar.is_file() and is_contained_regular(icon, install_root):
            icon.parent.mkdir(parents=True, exist_ok=True)
            extract_asar_icon(asar, icon)

    sandbox = find_contained_sandbox(install_root)
    if sandbox is not None:
        os.chmod(sandbox, 0o755)  # NOSONAR
