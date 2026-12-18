"""
app.py
------
Production-Grade Dark-Mode SaaS Admin Dashboard for YouTube Shorts Automation.

Hosted FREE on Streamlit Community Cloud.
All video rendering & YouTube uploads execute EXCLUSIVELY on GitHub Actions
cloud runners via workflow_dispatch — keeping your personal IP and device isolated.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from firebase_media import (
    FIREBASE_MEDIA_PREFIX,
    FirebaseMediaStore,
)
from github_sync import GitHubSync

# ==============================================================================
# Page Config & Design System
# ==============================================================================

st.set_page_config(
    page_title="ShortsCloud • Control Studio",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

UPLOAD_QUOTA_COST = 1600
DEFAULT_DAILY_QUOTA = 10000
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg")


def inject_saas_css() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

        :root {
            --bg: #090d16;
            --surface: rgba(255, 255, 255, 0.04);
            --surface-2: #141c33;
            --border: rgba(255, 255, 255, 0.09);
            --border-light: rgba(255, 255, 255, 0.14);
            --text: #f3f6fc;
            --muted: #a5b4fc;
            --primary: #6366f1;
            --primary-hover: #4f46e5;
            --emerald: #10b981;
            --amber: #f59e0b;
            --rose: #f43f5e;
        }

        html, body, [class*="css"] {
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
            overflow-x: hidden !important;
        }

        .stApp {
            background: radial-gradient(circle at top left, #141c33 0%, #090d16 55%, #06080f 100%);
            color: #f3f6fc;
            overflow-x: hidden !important;
        }

        /* Clean main container spacing */
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 3rem;
            max-width: 1380px;
        }

        /* Sidebar styling */
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0d1322 0%, #090d16 100%);
            border-right: 1px solid rgba(255, 255, 255, 0.08);
        }

        /* Hero Banner */
        .sc-hero {
            background: linear-gradient(135deg, rgba(99, 102, 241, 0.18), rgba(16, 185, 129, 0.08));
            border: 1px solid rgba(255, 255, 255, 0.12);
            border-radius: 20px;
            padding: 22px 26px;
            margin-bottom: 18px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 12px;
        }
        .sc-title {
            font-size: 1.65rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            margin: 0;
            color: #ffffff;
        }
        .sc-sub {
            color: #a5b4fc;
            font-size: 0.92rem;
            margin: 4px 0 0 0;
        }
        .sc-pill {
            background: rgba(16, 185, 129, 0.16);
            border: 1px solid rgba(16, 185, 129, 0.45);
            color: #6ee7b7;
            padding: 7px 14px;
            border-radius: 999px;
            font-size: 0.84rem;
            font-weight: 600;
            white-space: nowrap;
        }
        .sc-pill-warn {
            background: rgba(245, 158, 11, 0.16);
            border-color: rgba(245, 158, 11, 0.45);
            color: #fcd34d;
        }
        .sc-card {
            background: rgba(255, 255, 255, 0.04);
            border: 1px solid rgba(255, 255, 255, 0.09);
            border-radius: 16px;
            padding: 18px 20px;
            margin-bottom: 14px;
        }
        [data-testid="stFileUploaderDropzone"] {
            border: 1.5px dashed rgba(129, 140, 248, 0.55) !important;
            border-radius: 16px !important;
            background: rgba(79, 70, 229, 0.07) !important;
            padding: 20px !important;
        }

        /* Brand Header */
        .brand-wrap {
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.75rem;
            padding: 0.9rem 1.2rem;
            margin-bottom: 1.1rem;
            background: linear-gradient(135deg, rgba(17,24,39,0.95), rgba(22,31,51,0.9));
            border: 1px solid var(--border);
            border-radius: 14px;
        }
        .brand-title {
            font-size: 1.25rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            color: var(--text);
            margin: 0;
        }
        .brand-sub {
            font-size: 0.8rem;
            color: var(--muted);
            margin: 2px 0 0 0;
        }

        /* Status Pills */
        .pill {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 4px 11px;
            border-radius: 999px;
            font-size: 0.75rem;
            font-weight: 600;
            border: 1px solid transparent;
            white-space: nowrap;
        }
        .pill-ok {
            background: rgba(16, 185, 129, 0.12);
            color: #34D399;
            border-color: rgba(16, 185, 129, 0.3);
        }
        .pill-warn {
            background: rgba(245, 158, 11, 0.12);
            color: #FBBF24;
            border-color: rgba(245, 158, 11, 0.3);
        }
        .pill-err {
            background: rgba(244, 63, 94, 0.12);
            color: #FB7185;
            border-color: rgba(244, 63, 94, 0.3);
        }
        .pill-info {
            background: rgba(99, 102, 241, 0.14);
            color: #A5B4FC;
            border-color: rgba(99, 102, 241, 0.35);
        }

        /* SaaS KPI Cards */
        .kpi-card {
            background: linear-gradient(180deg, rgba(22,31,51,0.92), rgba(17,24,39,0.95));
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 1.1rem 1.2rem;
            height: 100%;
            transition: border-color 0.2s ease, transform 0.15s ease;
        }
        .kpi-card:hover {
            border-color: var(--primary);
            transform: translateY(-1px);
        }
        .kpi-label {
            font-size: 0.75rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: var(--muted);
            margin-bottom: 0.45rem;
        }
        .kpi-value {
            font-size: 1.75rem;
            font-weight: 800;
            color: var(--text);
            line-height: 1.15;
            margin-bottom: 0.35rem;
        }
        .kpi-meta {
            font-size: 0.78rem;
            color: var(--muted);
        }

        /* Section Cards */
        .section-card {
            background: rgba(17, 24, 39, 0.88);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 1.1rem 1.25rem;
            margin-bottom: 1rem;
        }
        .section-title {
            font-size: 1rem;
            font-weight: 700;
            color: var(--text);
            margin: 0 0 0.25rem 0;
        }
        .section-desc {
            font-size: 0.82rem;
            color: var(--muted);
            margin: 0 0 0.75rem 0;
        }

        /* Touch-friendly SaaS buttons */
        div.stButton > button,
        div.stDownloadButton > button {
            width: 100%;
            min-height: 48px !important;
            border-radius: 12px !important;
            font-weight: 700 !important;
            font-size: 0.95rem !important;
            border: 1px solid rgba(255, 255, 255, 0.14) !important;
            background: linear-gradient(135deg, #4f46e5 0%, #6366f1 100%) !important;
            color: #ffffff !important;
            transition: transform 0.15s ease, box-shadow 0.15s ease !important;
        }
        div.stButton > button:hover,
        div.stDownloadButton > button:hover {
            transform: translateY(-1px);
            box-shadow: 0 10px 24px rgba(79, 70, 229, 0.35);
        }

        /* Inputs & selects */
        .stTextInput input,
        .stTextArea textarea,
        .stNumberInput input,
        div[data-baseweb="select"] > div {
            background-color: #0F172A !important;
            border: 1px solid var(--border-light) !important;
            border-radius: 10px !important;
            color: var(--text) !important;
        }

        /* Login Box */
        .login-box {
            max-width: 420px;
            margin: 4rem auto 1rem auto;
            padding: 2rem 1.8rem;
            background: linear-gradient(180deg, #161F33 0%, #111827 100%);
            border: 1px solid var(--border-light);
            border-radius: 18px;
            box-shadow: 0 24px 50px -20px rgba(0, 0, 0, 0.75);
            text-align: center;
        }

        /* Mobile responsive rules — zero horizontal overflow */
        @media (max-width: 768px) {
            .block-container {
                padding-left: 0.75rem !important;
                padding-right: 0.75rem !important;
                padding-top: 0.9rem !important;
            }
            .brand-wrap {
                padding: 0.8rem 0.95rem;
            }
            .brand-title {
                font-size: 1.05rem;
            }
            .kpi-card {
                padding: 0.85rem 0.95rem;
                margin-bottom: 0.5rem;
            }
            .kpi-value {
                font-size: 1.4rem;
            }
            div[data-testid="stHorizontalBlock"] {
                gap: 0.6rem !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


# ==============================================================================
# Auth Guard (st.secrets["ADMIN_PASSWORD"])
# ==============================================================================


def _get_admin_password() -> str:
    try:
        if "ADMIN_PASSWORD" in st.secrets:
            return str(st.secrets["ADMIN_PASSWORD"])
    except Exception:
        pass
    return os.getenv("ADMIN_PASSWORD", "")


def require_login() -> bool:
    if st.session_state.get("authenticated", False):
        return True

    expected = _get_admin_password()
    st.markdown(
        """
        <div class="login-box">
            <div style="font-size:2.1rem; margin-bottom:0.4rem;">⚡</div>
            <h2 style="margin:0; font-size:1.35rem; font-weight:800; color:#F8FAFC;">ShortsCloud Admin</h2>
            <p style="margin:0.4rem 0 0 0; font-size:0.84rem; color:#94A3B8;">
                Encrypted Cloud Automation Control Plane
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_l, col_c, col_r = st.columns([1, 1.3, 1])
    with col_c:
        if not expected:
            st.warning(
                "ADMIN_PASSWORD is not set in `.streamlit/secrets.toml` or environment variables. "
                "Add `ADMIN_PASSWORD` to Streamlit Secrets to secure your dashboard."
            )
            with st.form("dev_unlock"):
                if st.form_submit_button("Continue in Local Setup Mode", type="primary"):
                    st.session_state["authenticated"] = True
                    st.rerun()
            return False

        with st.form("login_form"):
            pw = st.text_input("Admin Password", type="password", placeholder="Enter admin password")
            submit = st.form_submit_button("Sign In to Command Center", type="primary")
            if submit:
                if hmac.compare_digest(pw.encode("utf-8"), expected.encode("utf-8")):
                    st.session_state["authenticated"] = True
                    st.rerun()
                else:
                    st.error("Invalid password. Please try again.")
    return False


# ==============================================================================
# Helpers & Data Loading
# ==============================================================================


@st.cache_resource
def get_sync() -> GitHubSync:
    return GitHubSync()


@st.cache_resource
def get_media_store() -> FirebaseMediaStore:
    return FirebaseMediaStore()


def sanitize_filename(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9._-]", "_", name.strip())
    return clean or f"asset_{uuid.uuid4().hex[:8]}"


def load_dashboard_state(sync: GitHubSync) -> Dict[str, Any]:
    channels = sync.read_json_file("data/channels.json", default=[])
    if not isinstance(channels, list):
        channels = []
    projects = sync.read_json_file("data/projects.json", default=[])
    if not isinstance(projects, list):
        projects = []
    quota_state = sync.read_json_file("data/quota_state.json", default={})
    if not isinstance(quota_state, dict):
        quota_state = {}
    latest_run = sync.read_json_file("data/logs/latest_run.json", default={})
    if not isinstance(latest_run, dict):
        latest_run = {}
    history = sync.read_jsonl_file("data/logs/upload_history.jsonl")
    return {
        "channels": channels,
        "projects": projects,
        "quota_state": quota_state,
        "latest_run": latest_run,
        "history": history,
    }


def compute_kpis(state: Dict[str, Any]) -> Dict[str, Any]:
    channels = state["channels"]
    projects = state["projects"]
    quota_state = state["quota_state"]
    history = state["history"]
    latest = state["latest_run"]

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    uploaded_today = sum(
        1
        for h in history
        if str(h.get("timestamp", "")).startswith(today)
        and h.get("status") in ("success", "dry_run")
    )
    enabled_channels = sum(1 for c in channels if c.get("enabled", True))

    active_projects = [p for p in projects if p.get("enabled", True)]
    total_limit = sum(int(p.get("daily_limit", DEFAULT_DAILY_QUOTA)) for p in active_projects)
    proj_usage = quota_state.get("projects", {}) if quota_state.get("date") == today else {}
    total_used = sum(int(proj_usage.get(str(p.get("project_id", "")), {}).get("used", 0)) for p in active_projects)
    remaining_units = max(total_limit - total_used, 0)
    health_pct = int(round((remaining_units / total_limit) * 100)) if total_limit > 0 else 0

    last_status = "No runs yet"
    last_meta = "Trigger a batch to start"
    if latest:
        ok = latest.get("success", 0)
        fail = latest.get("failed", 0)
        batch = latest.get("batch", "?")
        last_status = f"Batch {batch} • {ok} OK"
        last_meta = f"{fail} failed • {str(latest.get('finished_at', ''))[:16].replace('T', ' ')} UTC"

    return {
        "total_channels": len(channels),
        "enabled_channels": enabled_channels,
        "uploaded_today": uploaded_today,
        "total_projects": len(active_projects),
        "remaining_units": remaining_units,
        "total_limit": total_limit,
        "health_pct": health_pct,
        "remaining_uploads": remaining_units // UPLOAD_QUOTA_COST,
        "last_status": last_status,
        "last_meta": last_meta,
    }


def render_kpi_card(label: str, value: str, meta: str) -> None:
    st.markdown(
        f"""
        <div class="kpi-card">
            <div class="kpi-label">{label}</div>
            <div class="kpi-value">{value}</div>
            <div class="kpi-meta">{meta}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_header(sync: GitHubSync, page_label: str) -> None:
    if sync.is_configured:
        badge = f'<div class="sc-pill">● Cloud Ready • {sync.repo}</div>'
    else:
        badge = '<div class="sc-pill sc-pill-warn">● Local Preview Mode</div>'
    st.markdown(
        f"""
        <div class="sc-hero">
            <div>
                <div class="sc-title">⚡ ShortsCloud Studio — {page_label}</div>
                <div class="sc-sub">ایک کلک میں میڈیا اپلوڈ، پریویو اور کلاؤڈ بیچ لانچ</div>
            </div>
            {badge}
        </div>
        """,
        unsafe_allow_html=True,
    )


# ==============================================================================
# Page 1: Command Center
# ==============================================================================


def page_command_center(sync: GitHubSync, state: Dict[str, Any]) -> None:
    render_header(sync, "Command Center")
    kpis = compute_kpis(state)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card(
            "Total Channels",
            f"{kpis['total_channels']}",
            f"{kpis['enabled_channels']} active across batches",
        )
    with c2:
        render_kpi_card(
            "Uploaded Today",
            f"{kpis['uploaded_today']}",
            f"UTC {datetime.now(timezone.utc).strftime('%Y-%m-%d')}",
        )
    with c3:
        render_kpi_card(
            "API Quota Health",
            f"{kpis['health_pct']}%",
            f"~{kpis['remaining_uploads']} uploads left ({kpis['total_projects']} GCP projects)",
        )
    with c4:
        render_kpi_card(
            "Last Run Status",
            kpis["last_status"],
            kpis["last_meta"],
        )

    st.markdown("<div style='height:0.9rem;'></div>", unsafe_allow_html=True)

    # Launch Controls
    st.markdown(
        """
        <div class="section-card">
            <p class="section-title">🚀 Cloud Batch Launcher</p>
            <p class="section-desc">
                One click dispatches an isolated GitHub Actions cloud runner. Your mobile/desktop IP and account are never touched.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.expander("⚙️ Run Configuration (Optional Overrides)", expanded=False):
        rc1, rc2, rc3, rc4 = st.columns(4)
        with rc1:
            video_mode = st.selectbox("Video Variation Mode", ["unique", "shared"], index=0)
        with rc2:
            duration = st.number_input("Duration (sec)", min_value=8, max_value=59, value=18)
        with rc3:
            num_images = st.slider("Images / Short", min_value=3, max_value=6, value=5)
        with rc4:
            max_channels = st.number_input("Max Channels (0 = All)", min_value=0, max_value=500, value=0)
        rc5, rc6 = st.columns(2)
        with rc5:
            title_override = st.text_input("Title Override (optional)", placeholder="Leave blank for channel template")
        with rc6:
            tags_override = st.text_input("Tags Override (comma-separated)", placeholder="shorts,viral,facts")
        desc_override = st.text_area("Description Override (optional)", height=70)
        dry_run = st.checkbox("Dry Run (simulate rotation & logging without uploading)", value=False)

    b1, b2, b3 = st.columns([1.3, 1.3, 0.9])
    with b1:
        if st.button("🚀 Launch Batch A", type="primary", use_container_width=True):
            with st.spinner("Dispatching Batch A to GitHub Actions..."):
                ok, msg = sync.trigger_workflow(
                    batch="A",
                    video_mode=video_mode,
                    duration=int(duration),
                    num_images=int(num_images),
                    dry_run=dry_run,
                    title=title_override,
                    description=desc_override,
                    tags=tags_override,
                    max_channels=int(max_channels),
                )
            if ok:
                st.success(msg)
            else:
                st.error(msg)
    with b2:
        if st.button("🚀 Launch Batch B", type="primary", use_container_width=True):
            with st.spinner("Dispatching Batch B to GitHub Actions..."):
                ok, msg = sync.trigger_workflow(
                    batch="B",
                    video_mode=video_mode,
                    duration=int(duration),
                    num_images=int(num_images),
                    dry_run=dry_run,
                    title=title_override,
                    description=desc_override,
                    tags=tags_override,
                    max_channels=int(max_channels),
                )
            if ok:
                st.success(msg)
            else:
                st.error(msg)
    with b3:
        if st.button("🔄 Refresh Status", use_container_width=True):
            st.rerun()

    st.markdown("<div style='height:0.8rem;'></div>", unsafe_allow_html=True)

    # Recent Cloud Workflow Runs
    st.markdown(
        """
        <div class="section-card">
            <p class="section-title">☁️ Recent GitHub Actions Cloud Runs</p>
            <p class="section-desc">Live execution telemetry pulled directly from GitHub REST API.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if sync.is_configured:
        runs = sync.get_recent_runs(limit=10)
        if runs:
            df_runs = pd.DataFrame(runs)
            df_runs["created_at"] = df_runs["created_at"].str.replace("T", " ").str.replace("Z", " UTC")
            st.dataframe(
                df_runs[["run_number", "name", "status", "conclusion", "created_at", "html_url"]],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "run_number": "Run #",
                    "name": "Workflow",
                    "status": "State",
                    "conclusion": "Result",
                    "created_at": "Started",
                    "html_url": st.column_config.LinkColumn("Logs Link", display_text="Open Run ↗"),
                },
            )
        else:
            st.info("No workflow runs recorded yet. Click Launch Batch A or B to start your first cloud run.")
    else:
        st.info(
            "Connect your GitHub repository in `.streamlit/secrets.toml` (or Streamlit Cloud Secrets) "
            "to trigger cloud runs and monitor live GitHub Actions telemetry."
        )


# ==============================================================================
# Page 2: Media Studio
# ==============================================================================


def page_media_studio(sync: GitHubSync) -> None:
    render_header(sync, "Media Studio")
    store = get_media_store()

    if store.is_configured:
        st.success(f"Connected to Firebase Storage: `{store.bucket_name}/{FIREBASE_MEDIA_PREFIX}`")
    else:
        st.info(
            "Firebase Storage secrets (`FIREBASE_SERVICE_ACCOUNT_JSON` & `FIREBASE_STORAGE_BUCKET`) "
            "are not set yet. Uploads are currently saved locally under `assets/` for preview."
        )

    all_media = store.list_media()
    images = [m for m in all_media if m.get("kind") == "image"]
    audios = [m for m in all_media if m.get("kind") == "audio"]

    m1, m2, m3 = st.columns(3)
    with m1:
        render_kpi_card("Image Pool", f"{len(images):,}", f"Stored in {FIREBASE_MEDIA_PREFIX}images/")
    with m2:
        render_kpi_card("Audio Tracks", f"{len(audios):,}", f"Stored in {FIREBASE_MEDIA_PREFIX}audio/")
    with m3:
        total_mb = sum(m.get("size", 0) for m in all_media) / (1024 * 1024)
        storage_label = "Firebase Storage" if store.is_configured else "Local Preview"
        render_kpi_card("Media Size", f"{total_mb:.1f} MB", f"Backend: {storage_label}")

    st.markdown("<div style='height:0.6rem;'></div>", unsafe_allow_html=True)

    # Single unified web app uploader
    st.markdown(
        f"""
        <div class="section-card">
            <p class="section-title">☁️ Upload Media</p>
            <p class="section-desc">
                Select images (JPG, PNG, WEBP) and audio tracks (MP3, WAV, M4A, AAC, OGG) from Mobile or Desktop.
                Files upload straight to <code>{FIREBASE_MEDIA_PREFIX}</code> — no GitHub repo commits or push errors.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    uploader_key = f"unified_media_uploader_{st.session_state.get('media_uploader_version', 0)}"
    selected_files = st.file_uploader(
        "Drop or select images and audio files",
        type=["jpg", "jpeg", "png", "webp", "mp3", "wav", "m4a", "aac", "ogg"],
        accept_multiple_files=True,
        key=uploader_key,
    )

    if st.button("☁️ Upload Media", type="primary", use_container_width=True, disabled=not selected_files):
        progress = st.progress(0.0)
        ok_items: List[Dict[str, Any]] = []
        errors: List[str] = []

        for idx, f in enumerate(selected_files, start=1):
            ok, info = store.upload_media(
                filename=f.name,
                file_bytes=f.getvalue(),
                content_type=getattr(f, "type", "") or "",
            )
            if ok:
                ok_items.append(info)
            else:
                errors.append(f"{f.name}: {info.get('error', 'Upload failed')}")
            progress.progress(idx / len(selected_files))

        if ok_items:
            st.session_state["last_upload_notice"] = (
                f"Uploaded {len(ok_items)} file(s) to `{FIREBASE_MEDIA_PREFIX}`."
            )
            st.session_state["media_uploader_version"] = st.session_state.get("media_uploader_version", 0) + 1
        if errors:
            st.session_state["last_upload_errors"] = errors
        st.rerun()

    if st.session_state.get("last_upload_notice"):
        st.success(st.session_state.pop("last_upload_notice"))
    if st.session_state.get("last_upload_errors"):
        for err in st.session_state.pop("last_upload_errors"):
            st.error(err)

    st.markdown("<div style='height:0.6rem;'></div>", unsafe_allow_html=True)

    # Immediate Gallery Preview
    st.markdown(
        """
        <div class="section-card">
            <p class="section-title">🖼️ Gallery Preview</p>
            <p class="section-desc">Live view of all images and audio tracks ready for the next batch run.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not all_media:
        st.info("No media uploaded yet. Select files above and click **Upload Media** to populate your library.")
        return

    if images:
        st.markdown(f"##### Images ({len(images)})")
        page_size = 12
        total_pages = max(1, (len(images) + page_size - 1) // page_size)
        page = (
            st.number_input("Gallery Page", min_value=1, max_value=total_pages, value=1, key="fb_gal_page")
            if total_pages > 1
            else 1
        )
        start = (page - 1) * page_size
        subset = images[start : start + page_size]

        cols = st.columns(4)
        for idx, img in enumerate(subset):
            with cols[idx % 4]:
                src = img.get("url") or img.get("local_path")
                if src:
                    st.image(src, caption=img["name"], use_container_width=True)
                if st.button("🗑️ Delete", key=f"del_img_{img['path']}", use_container_width=True):
                    ok, msg = store.delete_media(img["path"])
                    if ok:
                        st.toast(msg)
                        st.rerun()
                    else:
                        st.error(msg)

    if audios:
        st.markdown(f"##### Audio Tracks ({len(audios)})")
        for aud in audios:
            ac1, ac2, ac3 = st.columns([2.2, 2.2, 0.8])
            with ac1:
                st.markdown(f"**{aud['name']}**  \n`{round(aud.get('size', 0) / 1024, 1)} KB`")
            with ac2:
                src = aud.get("url") or aud.get("local_path")
                if src:
                    st.audio(src)
            with ac3:
                if st.button("🗑️", key=f"del_aud_{aud['path']}", use_container_width=True, help="Delete track"):
                    ok, msg = store.delete_media(aud["path"])
                    if ok:
                        st.toast(msg)
                        st.rerun()
                    else:
                        st.error(msg)


# ==============================================================================
# Page 3: Channel & Batch Manager
# ==============================================================================


def page_channels(sync: GitHubSync, state: Dict[str, Any]) -> None:
    render_header(sync, "Channel & Batch Manager")

    channels: List[Dict[str, Any]] = state["channels"]
    projects: List[Dict[str, Any]] = state["projects"]
    quota_state = state["quota_state"]
    history = state["history"]

    # Index last upload status per channel
    last_by_ch: Dict[str, Dict[str, Any]] = {}
    for h in history:
        cid = str(h.get("channel_id", ""))
        if cid:
            last_by_ch[cid] = h

    tab_list, tab_add, tab_proj = st.tabs(
        [f"📋 Channels ({len(channels)})", "➕ Add Channel", f"🔑 GCP Projects ({len(projects)})"]
    )

    with tab_list:
        f1, f2, f3 = st.columns([2, 1, 1])
        with f1:
            search = st.text_input("Search channel name / ID", placeholder="e.g., Facts, ch-001")
        with f2:
            batches = sorted({str(c.get("batch", "A")).upper() for c in channels} | {"A", "B"})
            batch_filter = st.selectbox("Filter Batch", ["ALL"] + batches)
        with f3:
            status_filter = st.selectbox("Filter State", ["ALL", "Enabled", "Disabled"])

        rows = []
        for c in channels:
            cid = str(c.get("id", ""))
            name = str(c.get("name", cid))
            batch = str(c.get("batch", "A")).upper()
            enabled = bool(c.get("enabled", True))

            if search and search.lower() not in name.lower() and search.lower() not in cid.lower():
                continue
            if batch_filter != "ALL" and batch != batch_filter:
                continue
            if status_filter == "Enabled" and not enabled:
                continue
            if status_filter == "Disabled" and enabled:
                continue

            last = last_by_ch.get(cid, {})
            rows.append(
                {
                    "ID": cid,
                    "Channel Name": name,
                    "Batch": batch,
                    "GCP Project": c.get("project_id", "—"),
                    "Proxy": "Yes" if c.get("proxy") else "No",
                    "Enabled": "Active" if enabled else "Paused",
                    "Last Status": last.get("status", "Never"),
                    "Last Upload": str(last.get("timestamp", "—"))[:16].replace("T", " "),
                }
            )

        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        else:
            st.info("No channels match your filters yet. Add channels in the 'Add Channel' tab.")

    with tab_add:
        project_ids = [str(p.get("project_id", "")) for p in projects if p.get("project_id")]
        with st.form("add_channel_form"):
            ac1, ac2 = st.columns(2)
            with ac1:
                ch_name = st.text_input("Channel Name *", placeholder="Apex Facts Daily")
                ch_batch = st.selectbox("Assigned Batch *", ["A", "B", "C", "D"])
                if project_ids:
                    ch_project = st.selectbox("Assigned Google Cloud Project", project_ids)
                else:
                    ch_project = st.text_input("Assigned Project ID", placeholder="yt-cloud-proj-01")
            with ac2:
                ch_niche = st.selectbox(
                    "Metadata Niche (Auto-Rotation)",
                    ["general", "facts", "motivation", "history", "tech", "finance"],
                    index=1,
                )
                ch_privacy = st.selectbox("Privacy Status", ["public", "unlisted", "private"], index=0)
                ch_proxy = st.text_input("Optional Proxy URL", placeholder="http://user:pass@ip:port")
                ch_tags = st.text_input("Default Tags (comma-separated)", value="shorts,viral")

            ch_token = st.text_area("OAuth2 Refresh Token *", placeholder="1//0g...", height=75)
            st.caption("Titles, descriptions, emojis & hashtags are auto-rotated uniquely for every video via `metadata.py`.")

            submitted = st.form_submit_button("💾 Save Channel to Database", type="primary")
            if submitted:
                if not ch_name.strip() or not ch_token.strip():
                    st.error("Channel Name and OAuth2 Refresh Token are required.")
                else:
                    new_id = f"ch-{len(channels) + 1:03d}"
                    new_ch = {
                        "id": new_id,
                        "name": ch_name.strip(),
                        "batch": ch_batch,
                        "niche": ch_niche,
                        "project_id": ch_project.strip(),
                        "refresh_token": ch_token.strip(),
                        "tokens": {ch_project.strip(): ch_token.strip()} if ch_project.strip() else {},
                        "proxy": ch_proxy.strip(),
                        "tags": [t.strip() for t in ch_tags.split(",") if t.strip()],
                        "category_id": "22",
                        "privacy_status": ch_privacy,
                        "enabled": True,
                    }
                    updated = list(channels) + [new_ch]
                    ok, msg = sync.write_json_file(
                        "data/channels.json",
                        updated,
                        message=f"feat(channels): add {new_ch['name']} ({new_id})",
                    )
                    if ok:
                        st.success(f"Added {ch_name}! ({msg})")
                        st.rerun()
                    else:
                        st.error(msg)

    with tab_proj:
        st.caption(
            "YouTube Data API v3 gives 10,000 units/day per project (~6 uploads/day). "
            "Add 8–15+ Google Cloud Projects here for automatic quota rotation."
        )
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        usage_map = quota_state.get("projects", {}) if quota_state.get("date") == today else {}

        if projects:
            for p in projects:
                pid = str(p.get("project_id", ""))
                limit = max(int(p.get("daily_limit", DEFAULT_DAILY_QUOTA)), 1)
                used = int(usage_map.get(pid, {}).get("used", 0))
                pct = min(used / limit, 1.0)
                st.markdown(f"**{p.get('label', pid)}** (`{pid}`) — {used:,} / {limit:,} units used today")
                st.progress(pct)
        else:
            st.info("No Google Cloud Projects added yet.")

        st.divider()
        with st.form("add_project_form"):
            st.markdown("##### ➕ Add Google Cloud Project to Rotation Pool")
            p1, p2 = st.columns(2)
            with p1:
                pid = st.text_input("Project ID *", placeholder="yt-cloud-proj-01")
                plabel = st.text_input("Friendly Label", placeholder="GCP Project 01 (Batch A)")
            with p2:
                plimit = st.number_input("Daily Quota Limit", min_value=1600, max_value=1000000, value=10000)
            pcid = st.text_input("OAuth Client ID *", placeholder="123456.apps.googleusercontent.com")
            pcsec = st.text_input("OAuth Client Secret *", type="password", placeholder="GOCSPX-...")
            if st.form_submit_button("💾 Add Project to Pool", type="primary"):
                if not pid.strip() or not pcid.strip() or not pcsec.strip():
                    st.error("Project ID, Client ID, and Client Secret are required.")
                else:
                    new_proj = {
                        "project_id": pid.strip(),
                        "label": plabel.strip() or pid.strip(),
                        "client_id": pcid.strip(),
                        "client_secret": pcsec.strip(),
                        "daily_limit": int(plimit),
                        "enabled": True,
                    }
                    updated = list(projects) + [new_proj]
                    ok, msg = sync.write_json_file(
                        "data/projects.json",
                        updated,
                        message=f"feat(projects): add GCP project {pid.strip()}",
                    )
                    if ok:
                        st.success(f"Added project {pid}! ({msg})")
                        st.rerun()
                    else:
                        st.error(msg)


# ==============================================================================
# Page 4: Live Logs & Performance Analytics
# ==============================================================================


def page_analytics(sync: GitHubSync, state: Dict[str, Any]) -> None:
    render_header(sync, "Logs & Analytics")
    history: List[Dict[str, Any]] = state["history"]

    if not history:
        st.info("No execution logs yet. Run a Batch or Dry Run from the Command Center to populate analytics.")
        return

    df = pd.DataFrame(history)
    df["date"] = df["timestamp"].astype(str).str[:10]

    total = len(df)
    ok_cnt = int((df["status"].isin(["success", "dry_run"])).sum())
    fail_cnt = int((df["status"] == "failed").sum())
    success_rate = round((ok_cnt / total) * 100, 1) if total else 0.0

    a1, a2, a3, a4 = st.columns(4)
    with a1:
        render_kpi_card("Total Attempts", f"{total:,}", "All-time cloud uploads")
    with a2:
        render_kpi_card("Successful", f"{ok_cnt:,}", "Completed Shorts")
    with a3:
        render_kpi_card("Failed", f"{fail_cnt:,}", "Isolated errors")
    with a4:
        render_kpi_card("Success Rate", f"{success_rate}%", "Batch reliability")

    ch1, ch2 = st.columns(2)
    with ch1:
        daily = df.groupby(["date", "status"], as_index=False).size()
        fig_daily = px.bar(
            daily,
            x="date",
            y="size",
            color="status",
            title="Daily Upload Volume",
            color_discrete_map={
                "success": "#10B981",
                "dry_run": "#6366F1",
                "failed": "#F43F5E",
                "skipped": "#F59E0B",
            },
            barmode="stack",
        )
        fig_daily.update_layout(
            template="plotly_dark",
            paper_bgcolor="#111827",
            plot_bgcolor="#111827",
            margin=dict(l=20, r=20, t=42, b=20),
            legend_title_text="",
            xaxis_title="",
            yaxis_title="Videos",
        )
        st.plotly_chart(fig_daily, use_container_width=True)

    with ch2:
        status_counts = df["status"].value_counts().reset_index()
        status_counts.columns = ["status", "count"]
        fig_pie = go.Figure(
            data=[
                go.Pie(
                    labels=status_counts["status"],
                    values=status_counts["count"],
                    hole=0.62,
                    marker=dict(
                        colors=[
                            {"success": "#10B981", "dry_run": "#6366F1", "failed": "#F43F5E", "skipped": "#F59E0B"}.get(
                                s, "#94A3B8"
                            )
                            for s in status_counts["status"]
                        ]
                    ),
                )
            ]
        )
        fig_pie.update_layout(
            title="Upload Outcome Breakdown",
            template="plotly_dark",
            paper_bgcolor="#111827",
            margin=dict(l=20, r=20, t=42, b=20),
        )
        st.plotly_chart(fig_pie, use_container_width=True)

    # Filterable logs & downloads
    st.markdown("##### Detailed Execution Logs")
    lf1, lf2 = st.columns([2, 1])
    with lf1:
        q = st.text_input("Search logs", placeholder="Channel name, video ID, error...")
    with lf2:
        st_filter = st.selectbox("Status", ["ALL", "success", "dry_run", "failed", "skipped"])

    filtered = df.copy()
    if st_filter != "ALL":
        filtered = filtered[filtered["status"] == st_filter]
    if q:
        mask = filtered.astype(str).apply(lambda col: col.str.contains(q, case=False, na=False)).any(axis=1)
        filtered = filtered[mask]

    filtered = filtered.sort_values("timestamp", ascending=False)
    st.dataframe(filtered, use_container_width=True, hide_index=True)

    dl1, dl2 = st.columns(2)
    with dl1:
        st.download_button(
            "⬇️ Download Logs (CSV)",
            data=filtered.to_csv(index=False).encode("utf-8"),
            file_name="yt_shorts_upload_logs.csv",
            mime="text/csv",
            use_container_width=True,
        )
    with dl2:
        st.download_button(
            "⬇️ Download Logs (JSON)",
            data=json.dumps(filtered.to_dict(orient="records"), indent=2).encode("utf-8"),
            file_name="yt_shorts_upload_logs.json",
            mime="application/json",
            use_container_width=True,
        )


# ==============================================================================
# App Entrypoint
# ==============================================================================


def main() -> None:
    inject_saas_css()
    if not require_login():
        return

    sync = get_sync()
    state = load_dashboard_state(sync)

    with st.sidebar:
        st.markdown(
            """
            <div style="padding:0.4rem 0 0.9rem 0;">
                <div style="font-size:1.15rem; font-weight:800; color:#F8FAFC;">⚡ ShortsCloud</div>
                <div style="font-size:0.75rem; color:#94A3B8;">Cloud Shorts Control Plane</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        page = st.radio(
            "Navigation",
            [
                "Command Center",
                "Media Studio",
                "Channel Manager",
                "Logs & Analytics",
            ],
            label_visibility="collapsed",
        )
        st.divider()
        if sync.is_configured:
            st.success(f"Connected: `{sync.repo}`")
        else:
            st.warning("Local Preview Mode")
            st.caption("Add `GITHUB_TOKEN` & `GITHUB_REPO` in Streamlit Secrets to enable cloud execution.")

        if st.button("🔒 Sign Out", use_container_width=True):
            st.session_state["authenticated"] = False
            st.rerun()

    if page == "Command Center":
        page_command_center(sync, state)
    elif page == "Media Studio":
        page_media_studio(sync)
    elif page == "Channel Manager":
        page_channels(sync, state)
    elif page == "Logs & Analytics":
        page_analytics(sync, state)


if __name__ == "__main__":
    main()

