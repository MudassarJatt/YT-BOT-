# ⚡ ShortsCloud — Free Cloud YouTube Shorts Automation Platform

A production-grade, dark-mode, mobile & desktop responsive YouTube Shorts Automation SaaS Dashboard that runs **100% free in the cloud** with **zero local IP/device risk**.

* **Frontend:** Streamlit Community Cloud (Free)
* **Backend Execution:** GitHub Actions Cloud Runners (Free)
* **Video Engine:** Fast 1080×1920 9:16 Shorts generator using FFmpeg (Ken Burns zoom/pan + crossfade + background music + unique SHA-256 hash per channel)
* **Uploader Engine:** Scalable 100–500+ channel batch runner with **Multi-Project API Quota Rotation** across 8–15+ Google Cloud Projects and optional per-channel proxies.

---

## Project Structure

```text
YT BOT/
├── .github/workflows/auto_upload.yml   # Cloud execution engine (workflow_dispatch)
├── .streamlit/
│   ├── config.toml                     # Dark mode SaaS theme
│   └── secrets.toml.example            # Template for Streamlit Cloud Secrets
├── assets/
│   ├── images/                         # Scalable pool (300 to 5,000+ images)
│   └── audio/                          # Background music tracks
├── data/
│   ├── projects.example.json           # Multi-project GCP pool schema
│   ├── channels.example.json           # Multi-channel database schema
│   ├── logs/                           # Execution logs (JSONL, JSON, CSV)
│   └── quota_state.json                # Auto-tracked daily quota per GCP project
├── app.py                              # Mobile + Desktop Streamlit SaaS Dashboard
├── github_sync.py                      # GitHub REST API bridge (dispatch + media upload)
├── video_maker.py                      # 1080x1920 Ken Burns + xfade video generator
├── uploader.py                         # Multi-channel uploader + quota rotation
└── requirements.txt
```

---

## Step-by-Step Free Deployment (GitHub + Streamlit Cloud)

### Step 1: Push Project to a Private GitHub Repository
1. Create a new **Private** repository on GitHub (e.g., `shortscloud-automation`).
2. Push this project folder to GitHub:
   ```bash
   git init
   git add .
   git commit -m "feat: initial ShortsCloud platform"
   git branch -M main
   git remote add origin https://github.com/<your-username>/<your-repo>.git
   git push -u origin main
   ```
   > `.gitignore` automatically protects local secrets (`credentials_template.json`, `tokens_output.json`, `data/channels.json`, `data/projects.json`, `.streamlit/secrets.toml`).

---

### Step 2: Add GitHub Repository Secrets (for Cloud Execution)
Go to your GitHub repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**:

1. **`GOOGLE_PROJECTS_JSON`** — JSON array of your Google Cloud Projects (copy format from `data/projects.example.json`).
2. **`CHANNELS_JSON`** — JSON array of your YouTube channels & refresh tokens (copy format from `data/channels.example.json`).
3. **`FIREBASE_STORAGE_BUCKET`** — Your Firebase Storage bucket name (e.g., `your-project.firebasestorage.app`).
4. **`FIREBASE_SERVICE_ACCOUNT_JSON`** — Your Firebase Service Account JSON key (used by Media Studio & the batch runner to read `shortscloud/media/` without GitHub push errors).

> GitHub Actions injects these strictly in memory at runtime — they are never committed to your repository.

---

### Step 3: Create a GitHub Personal Access Token (PAT)
1. Go to GitHub → **Settings** → **Developer settings** → **Personal access tokens** → **Tokens (classic)** (or Fine-grained tokens).
2. Grant scopes: **`repo`** and **`workflow`**.
3. Copy the token (`ghp_...`).

---

### Step 4: Deploy Dashboard Free on Streamlit Community Cloud
1. Go to [share.streamlit.io](https://share.streamlit.io) and sign in with GitHub.
2. Click **New app** → Select your repo, branch `main`, main file path **`app.py`**.
3. Open **Advanced settings** → **Secrets** and paste:
   ```toml
   ADMIN_PASSWORD = "your-strong-admin-password"
   GITHUB_TOKEN = "ghp_your_token"
   GITHUB_REPO = "your-username/your-repo"
   GITHUB_BRANCH = "main"
   GITHUB_WORKFLOW_FILE = "auto_upload.yml"
   FIREBASE_STORAGE_BUCKET = "your-project.firebasestorage.app"
   FIREBASE_SERVICE_ACCOUNT_JSON = '''{...paste full Firebase service account JSON...}'''
   ```
4. Click **Deploy!** Your mobile & desktop dashboard is now live 24/7 for free.

---

## Local Testing (Optional)

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Generate a sample Short video (add images to assets/images/ first)
python video_maker.py --num-images 5 --duration 15

# 3. Test uploader pipeline without uploading to YouTube
python uploader.py --batch A --dry-run

# 4. Launch dashboard locally
streamlit run app.py
```

---

## Multi-Project Quota Rotation Note
YouTube Data API v3 gives **10,000 units/day** per Google Cloud Project (~**6 uploads/day** at 1,600 units/upload).
* Add **8–15+ Google Cloud Projects** in `GOOGLE_PROJECTS_JSON` (or the **GCP Projects** tab in the dashboard).
* Because Google OAuth2 refresh tokens are bound to the OAuth Client ID that created them, supply a `tokens` map per channel (`{"project_id": "refresh_token"}`) for automatic cross-project rotation on the same channel.
* `data/quota_state.json` resets automatically every day at `00:00 UTC`.
