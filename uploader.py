"""
uploader.py
-----------
Scalable Multi-Channel YouTube Shorts Upload Engine.

Key Capabilities:
- Scales cleanly from 100 to 500+ channels organized into batches (A, B, C, ...)
- Multi-Project API Quota Rotation across 8-15+ Google Cloud Projects
  (tracks 10,000 units/day per project, 1,600 units/upload in data/quota_state.json)
- Optional per-channel HTTP/HTTPS/SOCKS proxy routing
- Natural upload pacing (no artificial sleep bottlenecks)
- Per-channel unique video rendering via video_maker.py (zero duplicate hashes)
- Robust error isolation: one failed token or quota limit never stops the batch
- Structured JSONL, JSON summary, and CSV execution logs for the Admin Dashboard
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httplib2
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from video_maker import (
    DEFAULT_AUDIO_DIR,
    DEFAULT_IMAGES_DIR,
    DEFAULT_OUTPUT_DIR,
    create_short_video,
)
from firebase_media import FirebaseMediaStore
from metadata import MetadataEngine

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
UPLOAD_QUOTA_COST = 1600
DEFAULT_DAILY_QUOTA = 10000

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
LOGS_DIR = DATA_DIR / "logs"

PROJECTS_FILE = DATA_DIR / "projects.json"
CHANNELS_FILE = DATA_DIR / "channels.json"
LEGACY_TOKENS_FILE = ROOT_DIR / "tokens_output.json"
QUOTA_STATE_FILE = DATA_DIR / "quota_state.json"

HISTORY_JSONL = LOGS_DIR / "upload_history.jsonl"
HISTORY_CSV = LOGS_DIR / "upload_history.csv"
LATEST_RUN_JSON = LOGS_DIR / "latest_run.json"

CSV_FIELDS = [
    "timestamp",
    "run_id",
    "batch",
    "channel_id",
    "channel_name",
    "project_id",
    "status",
    "video_id",
    "video_sha256",
    "metadata_hash",
    "title_hash",
    "description_hash",
    "duration_sec",
    "elapsed_sec",
    "proxy_used",
    "title",
    "error",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def _save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ==============================================================================
# Multi-Project Quota Manager (8-15+ Google Cloud Projects)
# ==============================================================================


class QuotaPool:
    """Tracks daily YouTube Data API v3 quota across multiple GCP projects."""

    def __init__(self, projects: List[Dict[str, Any]], state_path: Path = QUOTA_STATE_FILE) -> None:
        self.state_path = state_path
        self.projects: Dict[str, Dict[str, Any]] = {}
        self.order: List[str] = []

        for p in projects:
            if not p.get("enabled", True):
                continue
            pid = str(p.get("project_id") or p.get("label") or "").strip()
            if not pid or not p.get("client_id") or not p.get("client_secret"):
                continue
            self.projects[pid] = {
                "project_id": pid,
                "label": p.get("label", pid),
                "client_id": p["client_id"],
                "client_secret": p["client_secret"],
                "daily_limit": int(p.get("daily_limit", DEFAULT_DAILY_QUOTA)),
            }
            self.order.append(pid)

        self.state = self._load_state()

    def _load_state(self) -> Dict[str, Any]:
        today = utc_today()
        data = _load_json(self.state_path, {})
        if data.get("date") != today:
            return {"date": today, "projects": {}}
        data.setdefault("projects", {})
        return data

    def save(self) -> None:
        _save_json(self.state_path, self.state)

    def _entry(self, project_id: str) -> Dict[str, Any]:
        projs = self.state.setdefault("projects", {})
        return projs.setdefault(project_id, {"used": 0, "uploads": 0, "exhausted": False})

    def has_quota(self, project_id: str, cost: int = UPLOAD_QUOTA_COST) -> bool:
        proj = self.projects.get(project_id)
        if not proj:
            return False
        entry = self._entry(project_id)
        if entry.get("exhausted"):
            return False
        return (int(entry.get("used", 0)) + cost) <= int(proj["daily_limit"])

    def record_usage(self, project_id: str, cost: int = UPLOAD_QUOTA_COST) -> None:
        entry = self._entry(project_id)
        entry["used"] = int(entry.get("used", 0)) + cost
        entry["uploads"] = int(entry.get("uploads", 0)) + 1
        entry["last_used_at"] = utc_now_iso()
        proj = self.projects.get(project_id)
        if proj and entry["used"] + cost > int(proj["daily_limit"]):
            entry["exhausted"] = True
        self.save()

    def mark_exhausted(self, project_id: str, reason: str = "quotaExceeded") -> None:
        entry = self._entry(project_id)
        entry["exhausted"] = True
        entry["exhausted_reason"] = reason
        entry["exhausted_at"] = utc_now_iso()
        proj = self.projects.get(project_id)
        if proj:
            entry["used"] = max(int(entry.get("used", 0)), int(proj["daily_limit"]))
        self.save()

    def candidate_credentials(
        self, channel: Dict[str, Any]
    ) -> List[Tuple[str, str, str, str]]:
        """
        Return ordered list of (project_id, client_id, client_secret, refresh_token)
        for a channel, prioritizing its assigned project and rotating across any
        other linked project tokens that still have daily quota remaining.
        """
        candidates: List[Tuple[str, str, str, str]] = []
        seen_projects = set()

        token_map: Dict[str, str] = {}
        raw_tokens = channel.get("tokens")
        if isinstance(raw_tokens, dict):
            token_map = {str(k): str(v) for k, v in raw_tokens.items() if v}

        primary_pid = str(channel.get("project_id", "")).strip()
        primary_rt = str(channel.get("refresh_token", "")).strip()

        # 1) Primary assigned project (from project pool)
        if primary_pid and primary_pid in self.projects:
            rt = token_map.get(primary_pid) or primary_rt
            if rt and self.has_quota(primary_pid):
                p = self.projects[primary_pid]
                candidates.append((primary_pid, p["client_id"], p["client_secret"], rt))
                seen_projects.add(primary_pid)

        # 2) Additional mapped project tokens for seamless cross-project rotation
        for pid in self.order:
            if pid in seen_projects:
                continue
            rt = token_map.get(pid)
            if rt and self.has_quota(pid):
                p = self.projects[pid]
                candidates.append((pid, p["client_id"], p["client_secret"], rt))
                seen_projects.add(pid)

        # 3) Direct inline client_id / client_secret fallback (legacy schema compatibility)
        if not candidates and channel.get("client_id") and channel.get("client_secret") and primary_rt:
            fallback_pid = primary_pid or "inline-legacy"
            if fallback_pid not in self.projects or self.has_quota(fallback_pid):
                candidates.append(
                    (
                        fallback_pid,
                        channel["client_id"],
                        channel["client_secret"],
                        primary_rt,
                    )
                )

        # 4) Fallback: primary_rt against any available pool project not yet tried
        if not candidates and primary_rt:
            for pid in self.order:
                if pid in seen_projects:
                    continue
                if self.has_quota(pid):
                    p = self.projects[pid]
                    candidates.append((pid, p["client_id"], p["client_secret"], primary_rt))
                    seen_projects.add(pid)

        return candidates

    def health_summary(self) -> Dict[str, Any]:
        total_limit = sum(p["daily_limit"] for p in self.projects.values())
        total_used = sum(int(self._entry(pid).get("used", 0)) for pid in self.projects)
        active = sum(1 for pid in self.projects if self.has_quota(pid))
        return {
            "date": self.state.get("date", utc_today()),
            "total_projects": len(self.projects),
            "active_projects": active,
            "total_limit": total_limit,
            "total_used": total_used,
            "remaining_units": max(total_limit - total_used, 0),
            "remaining_uploads_est": max(total_limit - total_used, 0) // UPLOAD_QUOTA_COST,
        }


# ==============================================================================
# Loaders (supports Env Secrets for GitHub Actions + local JSON + legacy)
# ==============================================================================


def load_projects() -> List[Dict[str, Any]]:
    env_raw = os.getenv("GOOGLE_PROJECTS_JSON", "").strip()
    if env_raw:
        try:
            data = json.loads(env_raw)
            if isinstance(data, list):
                return data
        except json.JSONDecodeError as exc:
            print(f"[WARN] Invalid GOOGLE_PROJECTS_JSON secret: {exc}")

    if PROJECTS_FILE.exists():
        data = _load_json(PROJECTS_FILE, [])
        if isinstance(data, list):
            return data
    return []


def load_channels() -> List[Dict[str, Any]]:
    env_raw = os.getenv("CHANNELS_JSON", "").strip()
    if env_raw:
        try:
            data = json.loads(env_raw)
            if isinstance(data, list):
                return data
        except json.JSONDecodeError as exc:
            print(f"[WARN] Invalid CHANNELS_JSON secret: {exc}")

    if CHANNELS_FILE.exists():
        data = _load_json(CHANNELS_FILE, [])
        if isinstance(data, list):
            return data

    # Legacy fallback (existing tokens_output.json)
    if LEGACY_TOKENS_FILE.exists():
        data = _load_json(LEGACY_TOKENS_FILE, [])
        if isinstance(data, list):
            return data
    return []


# ==============================================================================
# YouTube API Client with optional Per-Channel Proxy
# ==============================================================================


def _build_proxy_http(proxy_url: str) -> httplib2.Http:
    parsed = urlparse(proxy_url)
    scheme = (parsed.scheme or "http").lower()
    if scheme == "socks5":
        proxy_type = httplib2.socks.PROXY_TYPE_SOCKS5
    elif scheme == "socks4":
        proxy_type = httplib2.socks.PROXY_TYPE_SOCKS4
    else:
        proxy_type = httplib2.socks.PROXY_TYPE_HTTP

    proxy_info = httplib2.ProxyInfo(
        proxy_type=proxy_type,
        proxy_host=parsed.hostname,
        proxy_port=parsed.port or (1080 if "socks" in scheme else 8080),
        proxy_user=parsed.username,
        proxy_pass=parsed.password,
    )
    return httplib2.Http(proxy_info=proxy_info, timeout=120)


def build_youtube_service(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    proxy_url: str = "",
):
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )
    if proxy_url:
        authed_http = AuthorizedHttp(creds, http=_build_proxy_http(proxy_url))
        return build("youtube", "v3", http=authed_http, cache_discovery=False)
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def _is_quota_error(exc: HttpError) -> bool:
    try:
        err_text = exc.content.decode("utf-8", errors="ignore")
    except Exception:
        err_text = str(exc)
    quota_markers = ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded")
    return any(marker in err_text for marker in quota_markers)


def upload_video_resumable(
    youtube_service,
    video_path: str,
    title: str,
    description: str,
    tags: List[str],
    category_id: str = "22",
    privacy_status: str = "public",
) -> str:
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": tags[:20],
            "categoryId": str(category_id),
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(video_path, mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    request = youtube_service.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )
    response = None
    while response is None:
        _, response = request.next_chunk()
    return str(response.get("id", ""))


# ==============================================================================
# Logging (JSONL + CSV + Latest Run Summary)
# ==============================================================================


def append_log(entry: Dict[str, Any]) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with open(HISTORY_JSONL, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    file_exists = HISTORY_CSV.exists() and HISTORY_CSV.stat().st_size > 0
    with open(HISTORY_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        if not file_exists:
            writer.writeheader()
        writer.writerow(entry)


# ==============================================================================
# Batch Runner
# ==============================================================================


def run_batch(
    batch: str,
    video_mode: str = "unique",
    duration: float = 18.0,
    num_images: int = 5,
    dry_run: bool = False,
    title_override: str = "",
    description_override: str = "",
    tags_override: str = "",
    max_channels: int = 0,
    keep_videos: bool = False,
) -> Dict[str, Any]:
    run_id = f"run-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    started_at = utc_now_iso()
    target_batch = batch.upper().strip()

    projects = load_projects()
    quota_pool = QuotaPool(projects)
    metadata_engine = MetadataEngine(persist=not dry_run)
    all_channels = load_channels()

    selected = [
        ch
        for ch in all_channels
        if ch.get("enabled", True)
        and (target_batch == "ALL" or str(ch.get("batch", "")).upper() == target_batch)
    ]
    if max_channels > 0:
        selected = selected[:max_channels]

    print(f"=== YouTube Shorts Cloud Engine | {run_id} ===")
    print(f"Batch: {target_batch} | Channels: {len(selected)} | Mode: {video_mode} | Dry Run: {dry_run}")
    print(f"Quota Pool: {quota_pool.health_summary()}")

    # Pull media library from Firebase Storage (`shortscloud/media/`) if configured
    if not dry_run and selected:
        media_store = FirebaseMediaStore()
        if media_store.is_configured:
            print("[INFO] Syncing media from Firebase Storage (shortscloud/media/)...")
            sync_stats = media_store.sync_to_local(DEFAULT_IMAGES_DIR, DEFAULT_AUDIO_DIR)
            print(f"[INFO] Media sync complete: {sync_stats}")
        else:
            print("[INFO] Firebase Storage not configured; using local assets/ folder.")

    shared_video_meta: Optional[Dict[str, Any]] = None
    if video_mode == "shared" and selected and not dry_run:
        print("[INFO] Rendering shared Short video for batch...")
        shared_video_meta = create_short_video(
            images_dir=DEFAULT_IMAGES_DIR,
            audio_dir=DEFAULT_AUDIO_DIR,
            num_images=num_images,
            duration=duration,
            channel_tag=f"batch-{target_batch}",
        )

    success_count = 0
    fail_count = 0
    skipped_count = 0

    for idx, ch in enumerate(selected, start=1):
        t0 = time.monotonic()
        ch_id = str(ch.get("id") or f"ch-{idx:03d}")
        ch_name = str(ch.get("name") or ch_id)
        proxy_url = str(ch.get("proxy") or "").strip()

        print(f"\n[{idx}/{len(selected)}] Channel: {ch_name} ({ch_id})")
        log_entry: Dict[str, Any] = {
            "timestamp": utc_now_iso(),
            "run_id": run_id,
            "batch": str(ch.get("batch", target_batch)).upper(),
            "channel_id": ch_id,
            "channel_name": ch_name,
            "project_id": str(ch.get("project_id", "")),
            "status": "failed",
            "video_id": "",
            "video_sha256": "",
            "metadata_hash": "",
            "title_hash": "",
            "description_hash": "",
            "duration_sec": 0,
            "elapsed_sec": 0,
            "proxy_used": bool(proxy_url),
            "title": "",
            "error": "",
        }

        local_video_to_cleanup: Optional[Path] = None
        try:
            candidates = quota_pool.candidate_credentials(ch)
            if not candidates and not dry_run:
                log_entry["status"] = "skipped"
                log_entry["error"] = "No available project with remaining quota / valid refresh token"
                skipped_count += 1
                print(f"  [SKIP] {log_entry['error']}")
                continue

            if dry_run:
                meta = metadata_engine.generate(
                    channel=ch,
                    theme_override=title_override,
                    description_override=description_override,
                    tags_override=tags_override,
                    seq_num=idx,
                )
                chosen_pid = candidates[0][0] if candidates else str(ch.get("project_id") or "dry-run-proj")
                log_entry["project_id"] = chosen_pid
                log_entry["status"] = "dry_run"
                log_entry["video_id"] = f"DRY_{uuid.uuid4().hex[:8]}"
                log_entry["duration_sec"] = round(duration, 2)
                log_entry["video_sha256"] = f"simulated-{uuid.uuid4().hex[:12]}"
                log_entry["title"] = meta["title"]
                log_entry["metadata_hash"] = meta["metadata_hash"]
                log_entry["title_hash"] = meta["title_hash"]
                log_entry["description_hash"] = meta["description_hash"]
                success_count += 1
                print(f"  [DRY RUN] Project='{chosen_pid}' | Title='{meta['title']}' | MetaHash={meta['metadata_hash']}")
                continue

            # Render unique video per channel or reuse shared video
            if video_mode == "shared" and shared_video_meta:
                vmeta = shared_video_meta
            else:
                vmeta = create_short_video(
                    images_dir=DEFAULT_IMAGES_DIR,
                    audio_dir=DEFAULT_AUDIO_DIR,
                    num_images=num_images,
                    duration=duration,
                    channel_tag=ch_id,
                )
                local_video_to_cleanup = Path(str(vmeta["output_path"]))

            # Generate unique, collision-free metadata tailored to this channel & clips
            meta = metadata_engine.generate(
                channel=ch,
                theme_override=title_override,
                description_override=description_override,
                tags_override=tags_override,
                asset_names=list(vmeta.get("images_used", [])),
                seq_num=idx,
            )
            title, desc, tags = meta["title"], meta["description"], meta["tags"]
            log_entry["title"] = title
            log_entry["metadata_hash"] = meta["metadata_hash"]
            log_entry["title_hash"] = meta["title_hash"]
            log_entry["description_hash"] = meta["description_hash"]
            log_entry["video_sha256"] = str(vmeta["sha256"])[:16]
            log_entry["duration_sec"] = vmeta["duration_sec"]

            # Attempt upload with automatic Multi-Project Quota Rotation
            uploaded = False
            last_error = ""
            for pid, cid, csec, rtoken in candidates:
                try:
                    log_entry["project_id"] = pid
                    print(f"  -> Uploading via project '{pid}'{' (proxy)' if proxy_url else ''}...")
                    yt = build_youtube_service(cid, csec, rtoken, proxy_url=proxy_url)
                    video_id = upload_video_resumable(
                        youtube_service=yt,
                        video_path=str(vmeta["output_path"]),
                        title=title,
                        description=desc,
                        tags=tags,
                        category_id=str(ch.get("category_id", "22")),
                        privacy_status=str(ch.get("privacy_status", "public")),
                    )
                    quota_pool.record_usage(pid, UPLOAD_QUOTA_COST)
                    log_entry["status"] = "success"
                    log_entry["video_id"] = video_id
                    success_count += 1
                    uploaded = True
                    print(f"  [OK] Uploaded Video ID: {video_id}")
                    break
                except HttpError as http_exc:
                    if _is_quota_error(http_exc):
                        quota_pool.mark_exhausted(pid, reason="quotaExceeded")
                        last_error = f"Quota exceeded on {pid}; rotated to next project"
                        print(f"  [ROTATE] {last_error}")
                        continue
                    last_error = f"HTTP {http_exc.resp.status}: {str(http_exc)[:240]}"
                    break
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {str(exc)[:240]}"
                    break

            if not uploaded:
                log_entry["status"] = "failed"
                log_entry["error"] = last_error or "All candidate projects exhausted or failed"
                fail_count += 1
                print(f"  [ERROR] {log_entry['error']}")

        except Exception as exc:
            log_entry["status"] = "failed"
            log_entry["error"] = f"{type(exc).__name__}: {str(exc)[:240]}"
            fail_count += 1
            print(f"  [ERROR] {log_entry['error']}")
        finally:
            log_entry["elapsed_sec"] = round(time.monotonic() - t0, 2)
            append_log(log_entry)
            if not keep_videos and local_video_to_cleanup and local_video_to_cleanup.exists():
                try:
                    local_video_to_cleanup.unlink()
                except OSError:
                    pass

    if not keep_videos and shared_video_meta:
        shared_path = Path(str(shared_video_meta["output_path"]))
        if shared_path.exists():
            try:
                shared_path.unlink()
            except OSError:
                pass

    summary = {
        "run_id": run_id,
        "batch": target_batch,
        "started_at": started_at,
        "finished_at": utc_now_iso(),
        "dry_run": dry_run,
        "total_channels": len(selected),
        "success": success_count,
        "failed": fail_count,
        "skipped": skipped_count,
        "quota_health": quota_pool.health_summary(),
    }
    _save_json(LATEST_RUN_JSON, summary)
    print(f"\n=== Run Complete: OK={success_count} | Failed={fail_count} | Skipped={skipped_count} ===")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Scalable Multi-Channel YouTube Shorts Uploader")
    parser.add_argument("--batch", default="A", help="Batch name (e.g., A, B, ALL)")
    parser.add_argument("--video-mode", choices=["unique", "shared"], default="unique")
    parser.add_argument("--duration", type=float, default=18.0)
    parser.add_argument("--num-images", type=int, default=5)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--title", default="")
    parser.add_argument("--description", default="")
    parser.add_argument("--tags", default="")
    parser.add_argument("--max-channels", type=int, default=0)
    parser.add_argument("--keep-videos", action="store_true")
    args = parser.parse_args()

    run_batch(
        batch=args.batch,
        video_mode=args.video_mode,
        duration=args.duration,
        num_images=args.num_images,
        dry_run=args.dry_run,
        title_override=args.title,
        description_override=args.description,
        tags_override=args.tags,
        max_channels=args.max_channels,
        keep_videos=args.keep_videos,
    )


if __name__ == "__main__":
    main()
