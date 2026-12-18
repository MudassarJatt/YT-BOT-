"""
github_sync.py
--------------
Cloud Execution & Repository Sync Bridge for YouTube Shorts Automation Platform.

Handles:
- Triggering GitHub Actions workflow via REST API (workflow_dispatch)
- Fetching recent workflow run statuses for the live Command Center
- Bulk uploading images & audio directly into assets/ via GitHub API
- Scalable directory listing using Git Trees API (handles 5,000+ images without
  hitting the 1,000-file Contents API limit)
- Reading & writing JSON configuration files (channels.json, projects.json, logs)
- Graceful local filesystem fallback when GitHub secrets are not yet configured
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import requests

ROOT_DIR = Path(__file__).resolve().parent
GITHUB_API_BASE = "https://api.github.com"


def _get_secret(key: str, default: str = "") -> str:
    """Read a config value from Streamlit secrets (if running in Streamlit) or env vars."""
    try:
        import streamlit as st

        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.getenv(key, default).strip()


class GitHubSync:
    """REST API client for GitHub Actions & repo storage with local fallback."""

    def __init__(
        self,
        token: Optional[str] = None,
        repo: Optional[str] = None,
        branch: Optional[str] = None,
        workflow_file: Optional[str] = None,
        timeout: int = 30,
    ) -> None:
        self.token = token if token is not None else _get_secret("GITHUB_TOKEN")
        self.repo = repo if repo is not None else _get_secret("GITHUB_REPO")
        self.branch = branch if branch is not None else _get_secret("GITHUB_BRANCH", "main")
        self.workflow_file = (
            workflow_file
            if workflow_file is not None
            else _get_secret("GITHUB_WORKFLOW_FILE", "auto_upload.yml")
        )
        self.timeout = timeout
        self.session = requests.Session()
        if self.token:
            self.session.headers.update(
                {
                    "Authorization": f"Bearer {self.token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                }
            )

    # ------------------------------------------------------------------
    # Status helpers
    # ------------------------------------------------------------------

    @property
    def is_configured(self) -> bool:
        """True when both GitHub token and owner/repo are provided."""
        return bool(self.token and self.repo and "/" in self.repo)

    def _repo_url(self, suffix: str) -> str:
        return f"{GITHUB_API_BASE}/repos/{self.repo}{suffix}"

    def _encode_path(self, repo_path: str) -> str:
        cleaned = repo_path.strip("/").replace("\\", "/")
        return quote(cleaned, safe="/")

    def test_connection(self) -> Tuple[bool, str]:
        """Verify token & repository access."""
        if not self.is_configured:
            return False, "GitHub secrets (GITHUB_TOKEN, GITHUB_REPO) are not configured."
        try:
            resp = self.session.get(self._repo_url(""), timeout=self.timeout)
            if resp.status_code == 200:
                data = resp.json()
                return True, f"Connected to {data.get('full_name')} (default: {data.get('default_branch')})"
            return False, f"GitHub API error {resp.status_code}: {resp.text[:200]}"
        except requests.RequestException as exc:
            return False, f"Network error: {exc}"

    # ------------------------------------------------------------------
    # Workflow dispatch & run monitoring
    # ------------------------------------------------------------------

    def trigger_workflow(
        self,
        batch: str,
        video_mode: str = "unique",
        duration: int = 18,
        num_images: int = 5,
        dry_run: bool = False,
        title: str = "",
        description: str = "",
        tags: str = "",
        max_channels: int = 0,
    ) -> Tuple[bool, str]:
        """Trigger `.github/workflows/auto_upload.yml` via workflow_dispatch."""
        if not self.is_configured:
            return (
                False,
                "GitHub connection not configured. Add GITHUB_TOKEN and GITHUB_REPO in Streamlit Secrets.",
            )

        inputs = {
            "batch": str(batch).upper(),
            "video_mode": str(video_mode),
            "duration": str(int(duration)),
            "num_images": str(int(num_images)),
            "dry_run": "true" if dry_run else "false",
            "title": str(title),
            "description": str(description),
            "tags": str(tags),
            "max_channels": str(int(max_channels)),
        }
        payload = {"ref": self.branch, "inputs": inputs}
        url = self._repo_url(f"/actions/workflows/{self.workflow_file}/dispatches")

        try:
            resp = self.session.post(url, json=payload, timeout=self.timeout)
            if resp.status_code == 204:
                return True, f"Batch {batch.upper()} dispatched to GitHub Actions ({self.repo})."
            return False, f"Dispatch failed ({resp.status_code}): {resp.text[:300]}"
        except requests.RequestException as exc:
            return False, f"Dispatch request failed: {exc}"

    def get_recent_runs(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Fetch recent runs of the auto_upload workflow."""
        if not self.is_configured:
            return []
        url = self._repo_url(f"/actions/workflows/{self.workflow_file}/runs")
        params = {"per_page": min(max(limit, 1), 50), "branch": self.branch}
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
            if resp.status_code != 200:
                return []
            runs = resp.json().get("workflow_runs", [])
            result = []
            for r in runs:
                result.append(
                    {
                        "id": r.get("id"),
                        "run_number": r.get("run_number"),
                        "name": r.get("display_title") or r.get("name"),
                        "status": r.get("status"),
                        "conclusion": r.get("conclusion") or "running",
                        "created_at": r.get("created_at"),
                        "updated_at": r.get("updated_at"),
                        "event": r.get("event"),
                        "html_url": r.get("html_url"),
                    }
                )
            return result
        except requests.RequestException:
            return []

    # ------------------------------------------------------------------
    # Repository file read / write (with local fallback)
    # ------------------------------------------------------------------

    def get_file_bytes(self, repo_path: str) -> Tuple[Optional[bytes], Optional[str]]:
        """Return (raw_bytes, sha) from GitHub or (raw_bytes, None) from local disk."""
        clean_path = repo_path.strip("/").replace("\\", "/")
        if not self.is_configured:
            local = ROOT_DIR / clean_path
            if local.exists() and local.is_file():
                return local.read_bytes(), None
            return None, None

        url = self._repo_url(f"/contents/{self._encode_path(clean_path)}")
        try:
            resp = self.session.get(url, params={"ref": self.branch}, timeout=self.timeout)
            if resp.status_code == 200:
                data = resp.json()
                sha = data.get("sha")
                content = data.get("content", "")
                if data.get("encoding") == "base64" and content:
                    return base64.b64decode(content), sha
                # Files > 1MB return download_url instead of inline base64
                download_url = data.get("download_url")
                if download_url:
                    raw_resp = self.session.get(download_url, timeout=self.timeout)
                    if raw_resp.status_code == 200:
                        return raw_resp.content, sha
                return b"", sha
            return None, None
        except requests.RequestException:
            return None, None

    def get_text_file(self, repo_path: str, default: str = "") -> str:
        raw, _ = self.get_file_bytes(repo_path)
        if raw is None:
            return default
        return raw.decode("utf-8-sig", errors="replace")

    def read_json_file(self, repo_path: str, default: Any = None) -> Any:
        text = self.get_text_file(repo_path, default="")
        if not text.strip():
            return default
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return default

    def read_jsonl_file(self, repo_path: str) -> List[Dict[str, Any]]:
        text = self.get_text_file(repo_path, default="")
        if not text.strip():
            return []
        rows: List[Dict[str, Any]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows

    def upload_file(
        self,
        repo_path: str,
        file_bytes: bytes,
        message: Optional[str] = None,
        overwrite: bool = True,
    ) -> Tuple[bool, str]:
        """Upload or update a file in GitHub repo (or local disk if unconfigured)."""
        clean_path = repo_path.strip("/").replace("\\", "/")
        commit_msg = message or f"chore(assets): upload {clean_path}"

        if not self.is_configured:
            local = ROOT_DIR / clean_path
            local.parent.mkdir(parents=True, exist_ok=True)
            if local.exists() and not overwrite:
                return False, f"File already exists locally: {clean_path}"
            local.write_bytes(file_bytes)
            return True, f"Saved locally: {clean_path}"

        url = self._repo_url(f"/contents/{self._encode_path(clean_path)}")
        sha: Optional[str] = None
        try:
            head = self.session.get(url, params={"ref": self.branch}, timeout=self.timeout)
            if head.status_code == 200:
                if not overwrite:
                    return False, f"File already exists in repo: {clean_path}"
                sha = head.json().get("sha")
        except requests.RequestException as exc:
            return False, f"Failed checking existing file: {exc}"

        payload: Dict[str, Any] = {
            "message": commit_msg,
            "content": base64.b64encode(file_bytes).decode("ascii"),
            "branch": self.branch,
        }
        if sha:
            payload["sha"] = sha

        try:
            resp = self.session.put(url, json=payload, timeout=self.timeout)
            if resp.status_code in (200, 201):
                return True, f"Uploaded to GitHub: {clean_path}"
            return False, f"Upload failed ({resp.status_code}): {resp.text[:250]}"
        except requests.RequestException as exc:
            return False, f"Upload request error: {exc}"

    def write_json_file(
        self,
        repo_path: str,
        data: Any,
        message: Optional[str] = None,
    ) -> Tuple[bool, str]:
        raw = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
        return self.upload_file(repo_path, raw, message=message or f"chore(data): update {repo_path}")

    def delete_file(
        self,
        repo_path: str,
        sha: Optional[str] = None,
        message: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """Delete a file from GitHub repo or local disk."""
        clean_path = repo_path.strip("/").replace("\\", "/")
        if not self.is_configured:
            local = ROOT_DIR / clean_path
            if local.exists():
                local.unlink()
                return True, f"Deleted locally: {clean_path}"
            return False, f"File not found locally: {clean_path}"

        if not sha:
            _, sha = self.get_file_bytes(clean_path)
        if not sha:
            return False, f"Could not find SHA for {clean_path}"

        url = self._repo_url(f"/contents/{self._encode_path(clean_path)}")
        payload = {
            "message": message or f"chore(assets): delete {clean_path}",
            "sha": sha,
            "branch": self.branch,
        }
        try:
            resp = self.session.delete(url, json=payload, timeout=self.timeout)
            if resp.status_code == 200:
                return True, f"Deleted from GitHub: {clean_path}"
            return False, f"Delete failed ({resp.status_code}): {resp.text[:200]}"
        except requests.RequestException as exc:
            return False, f"Delete request error: {exc}"

    # ------------------------------------------------------------------
    # Scalable directory listing (Git Trees API supports 5,000+ files)
    # ------------------------------------------------------------------

    def list_files(
        self,
        directory: str,
        extensions: Optional[Tuple[str, ...]] = None,
    ) -> List[Dict[str, Any]]:
        """List files under `directory`, scalable beyond GitHub's 1,000-file Contents limit."""
        prefix = directory.strip("/").replace("\\", "/")
        if prefix:
            prefix += "/"

        ext_set = tuple(e.lower() for e in extensions) if extensions else None

        if not self.is_configured:
            local_dir = ROOT_DIR / prefix
            if not local_dir.exists():
                return []
            items: List[Dict[str, Any]] = []
            with os.scandir(local_dir) as entries:
                for entry in entries:
                    if not entry.is_file():
                        continue
                    if entry.name.startswith("."):
                        continue
                    if ext_set and not entry.name.lower().endswith(ext_set):
                        continue
                    stat = entry.stat()
                    items.append(
                        {
                            "name": entry.name,
                            "path": f"{prefix}{entry.name}",
                            "size": stat.st_size,
                            "sha": None,
                            "local_path": entry.path,
                            "download_url": None,
                        }
                    )
            items.sort(key=lambda x: x["name"].lower())
            return items

        # Use recursive Git Trees API (supports up to 100,000 entries)
        tree_url = self._repo_url(f"/git/trees/{quote(self.branch, safe='')}")
        try:
            resp = self.session.get(tree_url, params={"recursive": "1"}, timeout=self.timeout)
            if resp.status_code == 200:
                tree = resp.json().get("tree", [])
                items = []
                for node in tree:
                    if node.get("type") != "blob":
                        continue
                    path = node.get("path", "")
                    if not path.startswith(prefix):
                        continue
                    rel_name = path[len(prefix) :]
                    if "/" in rel_name or rel_name.startswith("."):
                        continue
                    if ext_set and not rel_name.lower().endswith(ext_set):
                        continue
                    items.append(
                        {
                            "name": rel_name,
                            "path": path,
                            "size": node.get("size", 0),
                            "sha": node.get("sha"),
                            "local_path": None,
                            "download_url": (
                                f"https://raw.githubusercontent.com/{self.repo}/"
                                f"{self.branch}/{self._encode_path(path)}"
                            ),
                        }
                    )
                items.sort(key=lambda x: x["name"].lower())
                return items
            return []
        except requests.RequestException:
            return []

