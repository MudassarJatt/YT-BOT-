# -*- coding: utf-8 -*-
"""
YouTube Bot - Master Setup Wizard
Yeh script sab kuch khud karta hai:
  1. Google Cloud setup guide (step-by-step, browser kholta hai)
  2. Credentials input
  3. OAuth token generation (browser se)
  4. bot.py aur generate_tokens.py auto-generate karta hai
"""

import os, sys, json, time, webbrowser

# -- Dependency check --
try:
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
except ImportError:
    print("[!] Libraries install ho rahi hain...")
    os.system(f'"{sys.executable}" -m pip install google-auth google-api-python-client google-auth-oauthlib -q')
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

SCOPES         = ["https://www.googleapis.com/auth/youtube.upload"]
TOKENS_FILE    = "tokens_output.json"
BOT_FILE       = "bot.py"
TOKEN_GEN_FILE = "generate_tokens.py"
CREDS_FILE     = "credentials_template.json"

# ============================================================
# HELPERS
# ============================================================

def banner(text):
    line = "=" * 55
    print(f"\n{line}\n  {text}\n{line}")

def step(num, text):
    print(f"\n  >> Step {num}: {text}")
    print("  " + "-" * 45)

def pause(msg="  [Enter dabao jab tayyar ho]"):
    input(msg)

def load_tokens():
    if os.path.exists(TOKENS_FILE):
        with open(TOKENS_FILE, encoding="utf-8-sig") as f:
            return json.load(f)
    return []

def save_tokens(records):
    with open(TOKENS_FILE, "w") as f:
        json.dump(records, f, indent=2)

# ============================================================
# PART 1 -- Google Cloud Console Guide
# ============================================================

def guide_google_cloud():
    banner("PART 1 -- Google Cloud Console Setup")
    print("""
  Yeh aapko sirf PEHLI BAAR karna hai.
  Agar aapke paas pehle se client_id & client_secret
  hain toh 'y' dabao aur skip karo.
""")
    choice = input("  Kya aapke paas pehle se credentials hain? (y/n): ").strip().lower()
    if choice == "y":
        print("\n  Theek hai! Credentials input par ja rahe hain...\n")
        return

    step(1, "Google Cloud Project banao")
    print("  Browser khul raha hai...")
    time.sleep(1)
    webbrowser.open("https://console.cloud.google.com/projectcreate")
    print("""
  Browser mein:
    -> Project name likho  (e.g. YouTube Bot)
    -> CREATE button click karo
    -> Wait karo jab tak project ban jaye
""")
    pause()

    step(2, "YouTube Data API v3 Enable karo")
    print("  Browser khul raha hai...")
    time.sleep(1)
    webbrowser.open("https://console.cloud.google.com/apis/library/youtube.googleapis.com")
    print("""
  Browser mein:
    -> ENABLE button click karo
    -> Wapis aao jab enable ho jaye
""")
    pause()

    step(3, "OAuth Consent Screen configure karo")
    time.sleep(1)
    webbrowser.open("https://console.cloud.google.com/apis/credentials/consent")
    print("""
  Browser mein:
    -> External select karo -> CREATE
    -> App name likho (e.g. YT Uploader)
    -> Apni email dono jagah bharo
    -> SAVE AND CONTINUE teen baar click karo
""")
    pause()

    step(4, "Test Users add karo")
    print("""
  Browser mein Consent Screen page par:
    -> TEST USERS section mein
    -> + ADD USERS click karo
    -> Apni YouTube channel wali Gmail add karo
    -> SAVE karo
""")
    pause()

    step(5, "OAuth 2.0 Client ID banao")
    time.sleep(1)
    webbrowser.open("https://console.cloud.google.com/apis/credentials")
    print("""
  Browser mein:
    -> + CREATE CREDENTIALS click karo
    -> OAuth client ID select karo
    -> Application type: Desktop app select karo
    -> Koi bhi naam likho -> CREATE
    -> Popup mein:
         Client ID     -> copy karo
         Client Secret -> copy karo
    -> OK dabao
""")
    pause("  Credentials copy ho gaye? (Enter dabao)")

# ============================================================
# PART 2 -- Credentials Input
# ============================================================

def input_credentials():
    banner("PART 2 -- OAuth Credentials Enter Karo")
    print("""
  Aap kitne alag OAuth apps use karte hain?
  (Aksar sirf 1 hi kafi hota hai)
""")
    while True:
        try:
            n = int(input("  OAuth apps ki ginti (1-5): ").strip())
            if 1 <= n <= 5:
                break
        except ValueError:
            pass

    apps = []
    i = 0
    while i < n:
        print(f"\n  -- App {i+1} --")
        label   = input(f"  Label (e.g. Batch A): ").strip() or f"App {i+1}"
        cid     = input(f"  Client ID    : ").strip()
        csecret = input(f"  Client Secret: ").strip()
        if not cid or not csecret:
            print("  [!] Khali nahi ho sakti. Dobara try karo.")
            continue
        apps.append({"label": label, "client_id": cid, "client_secret": csecret})
        i += 1

    with open(CREDS_FILE, "w") as f:
        json.dump(apps, f, indent=2)
    print(f"\n  [OK] credentials_template.json save ho gaya ({len(apps)} app(s))\n")
    return apps

# ============================================================
# PART 3 -- Token Generation
# ============================================================

def select_app(apps):
    if len(apps) == 1:
        return apps[0]
    print("\n  Kaunsa app use karna hai?")
    for i, a in enumerate(apps, 1):
        print(f"    [{i}] {a['label']}")
    while True:
        try:
            c = int(input("  Number: ").strip())
            if 1 <= c <= len(apps):
                return apps[c - 1]
        except ValueError:
            pass

def run_oauth(client_id, client_secret, channel_name):
    config = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["urn:ietf:wg:oauth:2.0:oob", "http://localhost"]
        }
    }
    flow = InstalledAppFlow.from_client_config(config, scopes=SCOPES)
    print(f"""
  +--------------------------------------------+
  |  BROWSER PAR KARO ({channel_name}):
  |
  |  1. Sahi Gmail/YouTube account select karo
  |  2. Warning aaye toh bhi Continue click karo
  |  3. Allow / Select All -> Continue
  |  4. Browser band hoga -> token mil jayega
  +--------------------------------------------+
""")
    time.sleep(1)
    try:
        creds = flow.run_local_server(port=8080, prompt="consent",
                                      access_type="offline", open_browser=True)
    except OSError:
        creds = flow.run_local_server(port=0, prompt="consent",
                                      access_type="offline", open_browser=True)
    return creds.refresh_token

def generate_tokens_loop(apps):
    banner("PART 3 -- Har Channel Ka Token Generate Karo")
    print("""
  Har channel ke liye ek browser login karna hai.
  'done' likho jab sab channels complete ho jayen.
""")
    records = load_tokens()
    print(f"  ({len(records)} tokens pehle se saved)\n")

    while True:
        print("-" * 50)
        name = input("  Channel naam (ya 'done'): ").strip()
        if name.lower() in ("done", "quit", "q", ""):
            break

        batch = ""
        while batch not in ("A", "B"):
            batch = input("  Batch (A ya B): ").strip().upper()

        app = select_app(apps)

        print(f"\n  Browser khul raha hai '{name}' ke liye...")
        try:
            token = run_oauth(app["client_id"], app["client_secret"], name)
            rec = {
                "name": name, "batch": batch,
                "client_id": app["client_id"],
                "client_secret": app["client_secret"],
                "refresh_token": token
            }
            records.append(rec)
            save_tokens(records)
            print(f"\n  [OK] Token saved! '{name}' done. (Total: {len(records)})\n")
        except KeyboardInterrupt:
            print("\n  Skipped.")
        except Exception as e:
            print(f"\n  [ERROR] {e}\n")

    return records

# ============================================================
# PART 4 -- Generate bot.py
# ============================================================

def generate_bot_py(records):
    banner("PART 4 -- bot.py Generate Ho Raha Hai")

    db_lines = ["CHANNELS_DATABASE = ["]
    for r in records:
        db_lines.append(
            '    {\n'
            f'        "name": "{r["name"]}",\n'
            f'        "batch": "{r["batch"]}",\n'
            f'        "client_id": "{r["client_id"]}",\n'
            f'        "client_secret": "{r["client_secret"]}",\n'
            f'        "refresh_token": "{r["refresh_token"]}"\n'
            '    },'
        )
    db_lines.append("]")
    db_block = "\n".join(db_lines)

    bot_code = (
        '"""\n'
        'bot.py  --  YouTube Shorts Batch Uploader\n'
        'Auto-generated by setup.py\n'
        '"""\n\n'
        'import os, sys, time\n'
        'from google.oauth2.credentials import Credentials\n'
        'from googleapiclient.discovery import build\n'
        'from googleapiclient.http import MediaFileUpload\n\n'
        'SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]\n\n'
        '# --- Video Settings ---\n'
        'VIDEO_FILE_PATH = "videos/my_short.mp4"\n'
        'DEFAULT_TITLE       = "Amazing Fact #Shorts"\n'
        'DEFAULT_DESCRIPTION = "Subscribe for more! #shorts #viral"\n'
        'DEFAULT_TAGS        = ["shorts", "facts", "viral"]\n\n'
        '# --- Channels (auto-generated) ---\n'
        + db_block + '\n\n'
        'def get_youtube_service(ch):\n'
        '    creds = Credentials(\n'
        '        token=None,\n'
        '        refresh_token=ch["refresh_token"],\n'
        '        token_uri="https://oauth2.googleapis.com/token",\n'
        '        client_id=ch["client_id"],\n'
        '        client_secret=ch["client_secret"],\n'
        '        scopes=SCOPES\n'
        '    )\n'
        '    return build("youtube", "v3", credentials=creds)\n\n'
        'def upload_short(yt, video_file, title, description, tags):\n'
        '    body = {\n'
        '        "snippet": {"title": title, "description": description,\n'
        '                    "tags": tags, "categoryId": "22"},\n'
        '        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}\n'
        '    }\n'
        '    media = MediaFileUpload(video_file, chunksize=-1, resumable=True)\n'
        '    print(f"  Uploading to {yt}...")\n'
        '    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)\n'
        '    response = None\n'
        '    while response is None:\n'
        '        status, response = req.next_chunk()\n'
        '        if status:\n'
        '            print(f"  {int(status.progress()*100)}% done...")\n'
        '    print(f"  [OK] Video ID: {response.get(chr(105)+chr(100))}")\n\n'
        'def main():\n'
        '    if not os.path.exists(VIDEO_FILE_PATH):\n'
        '        print(f"[ERROR] Video nahi mili: {VIDEO_FILE_PATH}"); sys.exit(1)\n'
        '    batch = input("Batch (A ya B): ").strip().upper()\n'
        '    if batch not in ("A","B"):\n'
        '        print("Sirf A ya B likhein."); sys.exit(1)\n'
        '    channels = [c for c in CHANNELS_DATABASE if c["batch"] == batch]\n'
        '    if not channels:\n'
        '        print(f"Batch {batch} mein koi channel nahi."); sys.exit(1)\n'
        '    print(f"\\nBatch {batch} -- {len(channels)} channels\\n")\n'
        '    ok, fail = 0, 0\n'
        '    for i, ch in enumerate(channels, 1):\n'
        '        print(f"--- {i}/{len(channels)}: {ch[chr(110)+chr(97)+chr(109)+chr(101)]} ---")\n'
        '        try:\n'
        '            yt = get_youtube_service(ch)\n'
        '            upload_short(yt, VIDEO_FILE_PATH, DEFAULT_TITLE, DEFAULT_DESCRIPTION, DEFAULT_TAGS)\n'
        '            ok += 1\n'
        '        except Exception as e:\n'
        '            print(f"  [ERROR] {e}"); fail += 1\n'
        '    print(f"\\nDone! OK: {ok} | Failed: {fail}")\n\n'
        'if __name__ == "__main__":\n'
        '    main()\n'
    )

    with open(BOT_FILE, "w", encoding="utf-8") as f:
        f.write(bot_code)
    print(f"  [OK] {BOT_FILE} generate ho gaya! ({len(records)} channels)\n")


def generate_token_script():
    code = (
        '"""generate_tokens.py -- Standalone token generator"""\n'
        'import os, json, sys\n'
        'try:\n'
        '    from google_auth_oauthlib.flow import InstalledAppFlow\n'
        'except ImportError:\n'
        '    os.system(f\'"{sys.executable}" -m pip install google-auth-oauthlib -q\')\n'
        '    from google_auth_oauthlib.flow import InstalledAppFlow\n\n'
        'SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]\n'
        'CREDS_FILE = "credentials_template.json"\n'
        'OUTPUT_FILE = "tokens_output.json"\n\n'
        'def load_apps():\n'
        '    with open(CREDS_FILE) as f: apps = json.load(f)\n'
        '    return [a for a in apps if "YAHAN" not in a.get("client_id","")]\n\n'
        'def run_oauth(cid, csec):\n'
        '    cfg = {"installed":{"client_id":cid,"client_secret":csec,\n'
        '           "auth_uri":"https://accounts.google.com/o/oauth2/auth",\n'
        '           "token_uri":"https://oauth2.googleapis.com/token",\n'
        '           "redirect_uris":["urn:ietf:wg:oauth:2.0:oob","http://localhost"]}}\n'
        '    flow = InstalledAppFlow.from_client_config(cfg, scopes=SCOPES)\n'
        '    try: creds = flow.run_local_server(port=8080,prompt="consent",access_type="offline",open_browser=True)\n'
        '    except OSError: creds = flow.run_local_server(port=0,prompt="consent",access_type="offline",open_browser=True)\n'
        '    return creds.refresh_token\n\n'
        'def main():\n'
        '    apps = load_apps()\n'
        '    records = json.load(open(OUTPUT_FILE)) if os.path.exists(OUTPUT_FILE) else []\n'
        '    print(f"Token Generator -- {len(records)} saved")\n'
        '    while True:\n'
        '        name = input("Channel naam (ya done): ").strip()\n'
        '        if name.lower() in ("done","quit","q",""): break\n'
        '        batch = ""\n'
        '        while batch not in ("A","B"): batch = input("Batch A/B: ").strip().upper()\n'
        '        app = apps[0] if len(apps)==1 else apps[int(input("App number: "))-1]\n'
        '        try:\n'
        '            t = run_oauth(app["client_id"], app["client_secret"])\n'
        '            records.append({"name":name,"batch":batch,"client_id":app["client_id"],"client_secret":app["client_secret"],"refresh_token":t})\n'
        '            with open(OUTPUT_FILE,"w") as f: json.dump(records,f,indent=2)\n'
        '            print(f"[OK] Saved! Total: {len(records)}")\n'
        '        except Exception as e: print(f"Error: {e}")\n\n'
        'if __name__ == "__main__": main()\n'
    )
    with open(TOKEN_GEN_FILE, "w", encoding="utf-8") as f:
        f.write(code)
    print(f"  [OK] {TOKEN_GEN_FILE} generate ho gaya!\n")

# ============================================================
# MAIN
# ============================================================

def main():
    banner("YouTube Bot -- Complete Setup Wizard")
    print("""
  Yeh wizard karta hai:
    [OK] Google Cloud setup guide
    [OK] Credentials save karta hai
    [OK] Har channel ka token browser se leta hai
    [OK] bot.py aur generate_tokens.py banata hai
""")

    guide_google_cloud()
    apps = input_credentials()
    records = generate_tokens_loop(apps)

    if not records:
        print("\n[!] Koi token nahi hua. bot.py nahi banega.")
        print("    Baad mein: python generate_tokens.py\n")
    else:
        generate_bot_py(records)

    generate_token_script()

    banner("Setup Complete!")
    print("""
  Files ready:
    bot.py              -> Upload karne ke liye
    generate_tokens.py  -> Naye tokens ke liye
    tokens_output.json  -> Sab tokens

  Ab:
    1. Video rakho: videos/my_short.mp4
    2. Chalao: python bot.py
""")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nSetup band kiya gaya.")
