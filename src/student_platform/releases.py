"""App release packages: validation, storage, version comparison.

Uploaded installers are checked by content (not just by file name):
* Android: a ZIP (APK) that contains AndroidManifest.xml and classes.dex
* Windows: a Portable Executable (MZ header + PE signature), i.e. a real .exe installer
* macOS:   a .dmg (UDIF "koly" trailer) or a .zip that contains an .app bundle
Files are stored under generated names in RELEASES_DIR, never under the uploader's name.
"""

from __future__ import annotations

import base64
import hashlib
import io
import re
import struct
import zipfile
from pathlib import Path

from .settings import get_settings

PLATFORMS = {
    "android": {"label": "Android", "ext": "apk", "mime": "application/vnd.android.package-archive"},
    "windows": {"label": "Windows", "ext": "exe", "mime": "application/vnd.microsoft.portable-executable"},
    "macos": {"label": "macOS", "ext": "dmg", "mime": "application/x-apple-diskimage"},
}
MAX_UPLOAD_BYTES = 400 * 1024 * 1024
VERSION_RE = re.compile(r"^(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})$")
FILE_NAME_RE = re.compile(r"^StudentPlatform-(android|windows|macos)-\d+\.\d+\.\d+\.(apk|exe|dmg|zip)$")


class ReleaseError(ValueError):
    pass


def parse_version(v: str) -> tuple[int, int, int]:
    m = VERSION_RE.match((v or "").strip())
    if not m:
        raise ReleaseError("Version must look like 1.2.0 (three numbers separated by dots).")
    return tuple(int(x) for x in m.groups())  # type: ignore[return-value]


def is_newer(candidate: str, current: str) -> bool:
    try:
        return parse_version(candidate) > parse_version(current)
    except ReleaseError:
        return True  # unknown/garbled current version: offer the latest


def releases_dir() -> Path:
    d = get_settings().releases_dir
    d.mkdir(parents=True, exist_ok=True)
    return d


def validate_package(platform: str, head: bytes, path: Path) -> str:
    """Check the file really is an installer for `platform`; return the file extension to store it under."""
    if platform == "android":
        if not head.startswith(b"PK\x03\x04"):
            raise ReleaseError("This is not an Android APK (APK files are ZIP archives).")
        try:
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
        except zipfile.BadZipFile as exc:
            raise ReleaseError("The APK file is damaged (not a valid ZIP archive).") from exc
        if "AndroidManifest.xml" not in names or not any(n.startswith("classes") and n.endswith(".dex") for n in names):
            raise ReleaseError("This ZIP is not an Android app: AndroidManifest.xml or classes.dex is missing.")
        if not any(n.startswith("META-INF/") for n in names) and not _has_v2_signature(path):
            raise ReleaseError("The APK is not signed. Android refuses to install unsigned apps.")
        return "apk"
    if platform == "windows":
        if not head.startswith(b"MZ") or len(head) < 64:
            raise ReleaseError("This is not a Windows program (.exe files start with an 'MZ' header).")
        pe_offset = struct.unpack_from("<I", head, 0x3C)[0]
        if pe_offset + 4 > len(head) or head[pe_offset : pe_offset + 4] != b"PE\0\0":
            raise ReleaseError("This file has an MZ header but is not a valid Windows executable.")
        return "exe"
    if platform == "macos":
        if head.startswith(b"PK\x03\x04"):
            with zipfile.ZipFile(path) as z:
                if not any(".app/Contents/Info.plist" in n for n in z.namelist()):
                    raise ReleaseError("This ZIP does not contain a macOS .app bundle.")
            return "zip"
        with open(path, "rb") as fh:
            fh.seek(-512, 2)
            if fh.read(4) != b"koly":
                raise ReleaseError("This is not a macOS disk image (.dmg) or zipped .app.")
        return "dmg"
    raise ReleaseError("Unknown platform.")


def _has_v2_signature(path: Path) -> bool:
    """APK Signature Scheme v2+ block ('APK Sig Block 42') sits just before the ZIP central directory."""
    data = path.read_bytes()[-(1024 * 1024 * 4) :]  # the block is near the end
    return b"APK Sig Block 42" in data


def store_upload(platform: str, version: str, stream: io.BufferedIOBase) -> dict:
    """Stream an upload to disk with size limit + hashes, validate it, and move it into place."""
    if platform not in PLATFORMS:
        raise ReleaseError("Platform must be android, windows or macos.")
    parse_version(version)
    folder = releases_dir()
    tmp = folder / f".upload-{platform}-{version}.part"
    sha256, sha512, size, head = hashlib.sha256(), hashlib.sha512(), 0, b""
    try:
        with open(tmp, "wb") as out:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise ReleaseError("File too large (maximum 400 MB).")
                if len(head) < 4096:
                    head += chunk[: 4096 - len(head)]
                sha256.update(chunk)
                sha512.update(chunk)
                out.write(chunk)
        if size == 0:
            raise ReleaseError("The file is empty.")
        ext = validate_package(platform, head, tmp)
        final = folder / f"StudentPlatform-{platform}-{version}.{ext}"
        tmp.replace(final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return {
        "file_name": final.name,
        "size_bytes": size,
        "sha256": sha256.hexdigest(),
        "sha512_b64": base64.b64encode(sha512.digest()).decode("ascii"),
    }


def file_path(file_name: str) -> Path | None:
    if not FILE_NAME_RE.match(file_name or ""):
        return None
    path = get_settings().releases_dir / file_name
    return path if path.is_file() else None


def delete_file(file_name: str) -> None:
    path = file_path(file_name)
    if path:
        path.unlink(missing_ok=True)
