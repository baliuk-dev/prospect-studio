"""Checksums of the library.

file hash      sha256 of the file bytes (recorded in the manifest's "files")
render hash    sha256 of the canonical manifest WITHOUT media entries (previews): it covers
               every byte that affects a rendered site — this is the package hash that a
               demo pins and the lock records; any change of a released package changes it
media hash     sha256 of the media entries only: previews may be re-shot without a new version
The hash is computed from the manifest exactly as stored (not from the parsed model), so a
later library version with new optional fields cannot change the hash of an old package.
"""
import hashlib
import json


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def render_hash(raw_manifest: dict) -> str:
    data = {k: v for k, v in raw_manifest.items() if k != "previews"}
    data["files"] = {rel: e for rel, e in raw_manifest.get("files", {}).items()
                     if not (isinstance(e, dict) and e.get("role") == "media")}
    return sha256(canonical(data))


def media_hash(raw_manifest: dict) -> str:
    media = {rel: e for rel, e in raw_manifest.get("files", {}).items()
             if isinstance(e, dict) and e.get("role") == "media"}
    return sha256(canonical({"previews": raw_manifest.get("previews", {}), "files": media}))
