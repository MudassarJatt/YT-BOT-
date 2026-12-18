"""
firebase_media.py
-----------------
Firebase Storage media backend for ShortsCloud.

Stores all uploaded images & audio directly under `shortscloud/media/`
in Firebase Storage so Media Studio never pushes large binary files to GitHub.

Configuration (via Streamlit secrets or environment variables):
- FIREBASE_SERVICE_ACCOUNT_JSON : Full JSON string of your Firebase Service Account key
- FIREBASE_STORAGE_BUCKET       : Bucket name, e.g. `your-project.firebasestorage.app`
                                  or `your-project.appspot.com`

When Firebase secrets are not configured, functions gracefully fall back to local
`assets/images/` and `assets/audio/` directories for preview/testing.
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

ROOT_DIR = Path(__file__).resolve().parent
LOCAL_IMAGES_DIR = ROOT_DIR / "assets" / "images"
LOCAL_AUDIO_DIR = ROOT_DIR / "assets" / "audio"

FIREBASE_MEDIA_PREFIX = "shortscloud/media/"
FIREBASE_IMAGES_PREFIX = f"{FIREBASE_MEDIA_PREFIX}images/"
FIREBASE_AUDIO_PREFIX = f"{FIREBASE_MEDIA_PREFIX}audio/"

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg")
ALL_MEDIA_EXTS = IMAGE_EXTS + AUDIO_EXTS

_APP_NAME = "shortscloud_firebase_media"


def _get_secret(key: str, default: str = "") -> str:
    """Read a secret from Streamlit secrets (when available) or environment variables."""
    try:
        import streamlit as st

        if key in st.secrets:
            val = st.secrets[key]
            # Support TOML table form `[FIREBASE_SERVICE_ACCOUNT_JSON]` as well as string
            if isinstance(val, dict) or hasattr(val, "to_dict"):
                return json.dumps(dict(val))
            return str(val).strip()
    except Exception:
        pass
    return os.getenv(key, default).strip()


def sanitize_filename(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(name).name.strip())
    return clean or f"media_{uuid.uuid4().hex[:8]}"


def classify_media(filename: str) -> str:
    """Return 'image', 'audio', or 'other' based on file extension."""
    lower = filename.lower()
    if lower.endswith(IMAGE_EXTS):
        return "image"
    if lower.endswith(AUDIO_EXTS):
        return "audio"
    return "other"


def _build_download_url(bucket_name: str, blob_path: str, token: str) -> str:
    encoded = quote(blob_path, safe="")
    return f"https://firebasestorage.googleapis.com/v0/b/{bucket_name}/o/{encoded}?alt=media&token={token}"


class FirebaseMediaStore:
    """Lightweight Firebase Storage client scoped to `shortscloud/media/`."""

    def __init__(
        self,
        service_account_json: Optional[str] = None,
        bucket_name: Optional[str] = None,
    ) -> None:
        self.service_account_json = (
            service_account_json
            if service_account_json is not None
            else _get_secret("FIREBASE_SERVICE_ACCOUNT_JSON")
        )
        self.bucket_name = (
            bucket_name
            if bucket_name is not None
            else _get_secret("FIREBASE_STORAGE_BUCKET")
        )
        self._bucket = None
        self._init_error: str = ""

    @property
    def is_configured(self) -> bool:
        return bool(self.service_account_json and self.bucket_name)

    @property
    def init_error(self) -> str:
        return self._init_error

    def _get_bucket(self):
        if self._bucket is not None:
            return self._bucket
        if not self.is_configured:
            self._init_error = (
                "Missing FIREBASE_SERVICE_ACCOUNT_JSON or FIREBASE_STORAGE_BUCKET secret."
            )
            return None

        try:
            import firebase_admin
            from firebase_admin import credentials, storage

            cred_dict = json.loads(self.service_account_json)
            try:
                app = firebase_admin.get_app(_APP_NAME)
            except ValueError:
                cred = credentials.Certificate(cred_dict)
                app = firebase_admin.initialize_app(
                    cred,
                    {"storageBucket": self.bucket_name},
                    name=_APP_NAME,
                )
            self._bucket = storage.bucket(name=self.bucket_name, app=app)
            self._init_error = ""
            return self._bucket
        except Exception as exc:
            self._init_error = f"{type(exc).__name__}: {exc}"
            return None

    def _blob_url(self, blob) -> str:
        meta = blob.metadata or {}
        token = meta.get("firebaseStorageDownloadTokens")
        if token:
            first_token = str(token).split(",")[0].strip()
            if first_token:
                return _build_download_url(self.bucket_name, blob.name, first_token)
        try:
            return blob.generate_signed_url(
                version="v4",
                expiration=datetime.now(timezone.utc) + timedelta(hours=6),
                method="GET",
            )
        except Exception:
            return ""

    # ------------------------------------------------------------------
    # Upload
    # ------------------------------------------------------------------

    def upload_media(self, filename: str, file_bytes: bytes, content_type: str = "") -> Tuple[bool, Dict[str, Any]]:
        """
        Upload an image or audio file straight to `shortscloud/media/`.
        Returns (ok, info_dict) where info_dict contains name, path, kind, size, url or error.
        """
        safe_name = f"{uuid.uuid4().hex[:6]}_{sanitize_filename(filename)}"
        kind = classify_media(safe_name)
        if kind == "other":
            return False, {"error": f"Unsupported file type: {filename}"}

        guessed_ct = content_type or mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        subdir = "images" if kind == "image" else "audio"
        blob_path = f"{FIREBASE_MEDIA_PREFIX}{subdir}/{safe_name}"

        if not self.is_configured:
            target_dir = LOCAL_IMAGES_DIR if kind == "image" else LOCAL_AUDIO_DIR
            target_dir.mkdir(parents=True, exist_ok=True)
            local_path = target_dir / safe_name
            local_path.write_bytes(file_bytes)
            return True, {
                "name": safe_name,
                "path": f"assets/{subdir}/{safe_name}",
                "kind": kind,
                "size": len(file_bytes),
                "url": "",
                "local_path": str(local_path),
                "storage": "local",
            }

        bucket = self._get_bucket()
        if bucket is None:
            return False, {"error": self._init_error or "Failed to initialize Firebase Storage."}

        try:
            token = uuid.uuid4().hex
            blob = bucket.blob(blob_path)
            blob.metadata = {"firebaseStorageDownloadTokens": token}
            blob.upload_from_string(file_bytes, content_type=guessed_ct)
            url = _build_download_url(self.bucket_name, blob_path, token)
            return True, {
                "name": safe_name,
                "path": blob_path,
                "kind": kind,
                "size": len(file_bytes),
                "url": url,
                "local_path": None,
                "storage": "firebase",
            }
        except Exception as exc:
            return False, {"error": f"Firebase upload failed: {exc}"}

    # ------------------------------------------------------------------
    # Listing
    # ------------------------------------------------------------------

    def list_media(self) -> List[Dict[str, Any]]:
        """List all images & audio under `shortscloud/media/` (newest first)."""
        if not self.is_configured:
            return self._list_local_media()

        bucket = self._get_bucket()
        if bucket is None:
            return []

        items: List[Dict[str, Any]] = []
        try:
            for blob in bucket.list_blobs(prefix=FIREBASE_MEDIA_PREFIX):
                if blob.name.endswith("/"):
                    continue
                fname = Path(blob.name).name
                if fname.startswith("."):
                    continue
                kind = classify_media(fname)
                if kind == "other":
                    continue
                updated = blob.updated.isoformat() if getattr(blob, "updated", None) else ""
                items.append(
                    {
                        "name": fname,
                        "path": blob.name,
                        "kind": kind,
                        "size": int(getattr(blob, "size", 0) or 0),
                        "updated_at": updated,
                        "url": self._blob_url(blob),
                        "local_path": None,
                        "storage": "firebase",
                    }
                )
        except Exception:
            return []

        items.sort(key=lambda x: (x.get("updated_at", ""), x["name"]), reverse=True)
        return items

    def _list_local_media(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for kind, folder, exts in (
            ("image", LOCAL_IMAGES_DIR, IMAGE_EXTS),
            ("audio", LOCAL_AUDIO_DIR, AUDIO_EXTS),
        ):
            if not folder.exists():
                continue
            with os.scandir(folder) as entries:
                for entry in entries:
                    if not entry.is_file() or entry.name.startswith("."):
                        continue
                    if not entry.name.lower().endswith(exts):
                        continue
                    stat = entry.stat()
                    updated = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
                    items.append(
                        {
                            "name": entry.name,
                            "path": f"assets/{'images' if kind == 'image' else 'audio'}/{entry.name}",
                            "kind": kind,
                            "size": stat.st_size,
                            "updated_at": updated,
                            "url": "",
                            "local_path": entry.path,
                            "storage": "local",
                        }
                    )
        items.sort(key=lambda x: (x.get("updated_at", ""), x["name"]), reverse=True)
        return items

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------

    def delete_media(self, media_path: str) -> Tuple[bool, str]:
        if not self.is_configured:
            target = ROOT_DIR / media_path.strip("/").replace("\\", "/")
            if target.exists():
                target.unlink()
                return True, f"Deleted {target.name}"
            return False, f"File not found: {media_path}"

        bucket = self._get_bucket()
        if bucket is None:
            return False, self._init_error or "Firebase Storage not initialized."
        try:
            blob = bucket.blob(media_path)
            blob.delete()
            return True, f"Deleted {Path(media_path).name}"
        except Exception as exc:
            return False, f"Delete failed: {exc}"

    # ------------------------------------------------------------------
    # Batch Runner Sync (downloads Firebase media into local dirs)
    # ------------------------------------------------------------------

    def sync_to_local(
        self,
        images_dir: Path = LOCAL_IMAGES_DIR,
        audio_dir: Path = LOCAL_AUDIO_DIR,
    ) -> Dict[str, Any]:
        """
        Download images & audio from `shortscloud/media/` into local directories
        so `video_maker.py` can read them cleanly during batch execution.
        Skips files that already exist with matching size.
        """
        images_dir = Path(images_dir)
        audio_dir = Path(audio_dir)
        images_dir.mkdir(parents=True, exist_ok=True)
        audio_dir.mkdir(parents=True, exist_ok=True)

        if not self.is_configured:
            return {
                "source": "local",
                "downloaded_images": 0,
                "downloaded_audio": 0,
                "total_images": len([p for p in images_dir.iterdir() if p.is_file() and p.name.lower().endswith(IMAGE_EXTS)]),
                "total_audio": len([p for p in audio_dir.iterdir() if p.is_file() and p.name.lower().endswith(AUDIO_EXTS)]),
            }

        bucket = self._get_bucket()
        if bucket is None:
            raise RuntimeError(f"Firebase Storage initialization failed: {self._init_error}")

        dl_images = 0
        dl_audio = 0
        total_images = 0
        total_audio = 0

        for blob in bucket.list_blobs(prefix=FIREBASE_MEDIA_PREFIX):
            if blob.name.endswith("/"):
                continue
            fname = Path(blob.name).name
            if fname.startswith("."):
                continue
            kind = classify_media(fname)
            if kind == "other":
                continue

            target_dir = images_dir if kind == "image" else audio_dir
            dst = target_dir / fname
            remote_size = int(getattr(blob, "size", 0) or 0)

            if not (dst.exists() and dst.stat().st_size == remote_size and remote_size > 0):
                blob.download_to_filename(str(dst))
                if kind == "image":
                    dl_images += 1
                else:
                    dl_audio += 1

            if kind == "image":
                total_images += 1
            else:
                total_audio += 1

        return {
            "source": "firebase",
            "bucket": self.bucket_name,
            "prefix": FIREBASE_MEDIA_PREFIX,
            "downloaded_images": dl_images,
            "downloaded_audio": dl_audio,
            "total_images": total_images,
            "total_audio": total_audio,
        }

