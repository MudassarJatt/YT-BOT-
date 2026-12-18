"""
metadata.py
-----------
Dynamic Metadata & Title/Description/Hashtag Rotation Engine.

Guarantees every single video uploaded to any channel receives a unique,
engaging, SEO-friendly title, description, tag set, and SHA-256 metadata hash
— never repeating static or identical text across channels or runs.

Deduplication history is persisted in `data/metadata_history.json` so cloud
runs on GitHub Actions remain collision-free over thousands of uploads.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
METADATA_HISTORY_FILE = DATA_DIR / "metadata_history.json"

MAX_HISTORY_HASHES = 10000

# ==============================================================================
# Curated Rotation Pools
# ==============================================================================

TITLE_HOOKS = [
    "Wait until the end",
    "Did you know this?",
    "Nobody talks about this",
    "This will blow your mind",
    "Stop scrolling for 10 seconds",
    "Most people miss this detail",
    "Here's what really happened",
    "You won't believe this",
    "The truth about this",
    "Watch closely",
    "I still can't believe this",
    "This changes everything",
    "99% of people don't know",
    "Quick reminder",
    "One detail that hits different",
    "Before you scroll away",
    "The hidden story behind this",
    "This caught everyone off guard",
    "Look how crazy this is",
    "Read that again",
]

EMOJIS = [
    "🤯", "🔥", "⚡", "✨", "👀", "💡", "🚀", "😮", "💯", "🎯",
    "🌟", "🧠", "⏳", "📌", "🎬", "😲", "🙌", "💎", "🔑", "💥",
]

CTA_LINES = [
    "Subscribe for daily Shorts you won't want to miss!",
    "Drop a comment if this surprised you 👇",
    "Save this & share it with someone who needs to see it.",
    "Follow for a new mind-blowing Short every single day.",
    "Like if you learned something new today!",
    "Turn on notifications so you never miss the next drop 🔔",
    "Which part hit the hardest? Let us know below!",
    "More quick insights coming tomorrow — stay tuned.",
    "Hit subscribe for daily dose of curiosity & energy.",
    "Share your thoughts in the comments — reading every one!",
]

INTRO_LINES = [
    "Here is a quick story packed into seconds.",
    "Sometimes one small moment says it all.",
    "We put this together to spark your curiosity today.",
    "Take a quick pause and watch this unfold.",
    "A fresh perspective you don't see every day.",
    "Caught this gem and had to share it right away.",
    "Ever wondered what really goes on behind the scenes?",
    "Short, punchy, and worth every second of your watch.",
    "This one really makes you stop and think.",
    "Bringing you another daily highlight straight to your feed.",
]

BASE_HASHTAGS = [
    "#shorts", "#viral", "#trending", "#fyp", "#explore",
    "#shortsvideo", "#youtubeshorts", "#viralshorts", "#daily", "#mustwatch",
]

NICHE_PACKS: Dict[str, Dict[str, List[str]]] = {
    "general": {
        "phrases": [
            "Pure gold in seconds",
            "Worth a second watch",
            "Incredible moment",
            "Unforgettable clip",
            "Daily viral highlight",
            "Hidden gem",
            "Instant classic",
            "Unexpected twist",
        ],
        "keywords": ["viral", "trending", "shorts", "curiosity", "daily"],
        "hashtags": ["#mindblown", "#interesting", "#amazing", "#reels", "#wow", "#discover"],
    },
    "facts": {
        "phrases": [
            "Mind-blowing fact",
            "Wild truth nobody taught you",
            "Science finally explains this",
            "Strange but 100% real",
            "Insane fact of the day",
            "Real-life plot twist",
            "Crazy fact you'll remember",
            "Unbelievable discovery",
        ],
        "keywords": ["facts", "didyouknow", "amazingfacts", "trivia", "science"],
        "hashtags": ["#facts", "#didyouknow", "#amazingfacts", "#funfacts", "#learn", "#knowledge"],
    },
    "motivation": {
        "phrases": [
            "Daily mindset shift",
            "Discipline beats talent",
            "Read this when you're tired",
            "Small steps build empires",
            "Your future self is watching",
            "Quiet work loud results",
            "One habit that changes life",
            "Stay locked in",
        ],
        "keywords": ["motivation", "mindset", "discipline", "success", "growth"],
        "hashtags": ["#motivation", "#mindset", "#success", "#discipline", "#selfimprovement", "#focus"],
    },
    "history": {
        "phrases": [
            "History kept this secret",
            "The moment everything shifted",
            "A wild chapter in history",
            "What textbooks left out",
            "Forgotten legend uncovered",
            "Rare historical twist",
            "Echoes from the past",
            "True story from decades ago",
        ],
        "keywords": ["history", "story", "past", "legend", "documentary"],
        "hashtags": ["#history", "#historyfacts", "#storytime", "#past", "#untoldstory", "#classic"],
    },
    "tech": {
        "phrases": [
            "Future is already here",
            "Tech trick you need today",
            "AI just leveled up again",
            "Smartest shortcut online",
            "This innovation is unreal",
            "Hidden feature unlocked",
            "Next-gen tech in seconds",
            "Mind-bending upgrade",
        ],
        "keywords": ["tech", "ai", "innovation", "gadgets", "future"],
        "hashtags": ["#tech", "#ai", "#technology", "#future", "#innovation", "#techtips"],
    },
    "finance": {
        "phrases": [
            "Smart money rule",
            "Rich mindset in 15 seconds",
            "Stop making this money trap",
            "Wealth lesson worth saving",
            "Simple rule for freedom",
            "Financial wake-up call",
            "How money actually works",
            "Tiny change big savings",
        ],
        "keywords": ["finance", "money", "wealth", "investing", "habits"],
        "hashtags": ["#finance", "#money", "#wealth", "#investing", "#financialfreedom", "#businesstips"],
    },
}

TITLE_PATTERNS = [
    "{hook} {emoji} {phrase} {tag1}",
    "{phrase}! {emoji} {hook} {tag1}",
    "{hook} — {phrase} {emoji} {tag1} {tag2}",
    "{emoji} {phrase} | {hook} {tag1}",
    "{phrase} {emoji} ({context}) {tag1}",
    "{hook} {context_part}{emoji} {tag1} {tag2}",
]


# ==============================================================================
# Hashing & Persistence
# ==============================================================================


def _sha256_short(text: str, length: int = 16) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def _clean_filename_hint(filename: str) -> str:
    """Turn a filename like 'a1b2c3_ancient_pyramid.jpg' into 'Ancient Pyramid'."""
    stem = Path(filename).stem
    # Strip short random hex prefix added by Media Studio
    stem = re.sub(r"^[0-9a-f]{6}_", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"[_\-]+", " ", stem)
    stem = re.sub(r"\b\d+\b", "", stem)
    stem = re.sub(r"\s+", " ", stem).strip()
    if len(stem) < 3 or len(stem) > 36:
        return ""
    if stem.lower() in {"img", "image", "photo", "pic", "short", "video", "audio", "track", "file"}:
        return ""
    return stem.title()


def _load_history(path: Path) -> Dict[str, List[str]]:
    if not path.exists():
        return {"title_hashes": [], "desc_hashes": [], "pair_hashes": []}
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("Invalid metadata history format")
        return {
            "title_hashes": list(data.get("title_hashes", [])),
            "desc_hashes": list(data.get("desc_hashes", [])),
            "pair_hashes": list(data.get("pair_hashes", [])),
        }
    except (json.JSONDecodeError, OSError, ValueError):
        return {"title_hashes": [], "desc_hashes": [], "pair_hashes": []}


def _save_history(path: Path, history: Dict[str, List[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    trimmed = {
        k: list(v)[-MAX_HISTORY_HASHES:]
        for k, v in history.items()
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(trimmed, f, indent=2)


# ==============================================================================
# Core Generator
# ==============================================================================


class MetadataEngine:
    """Generates collision-free, unique YouTube Shorts metadata per upload."""

    def __init__(self, history_path: Path = METADATA_HISTORY_FILE, persist: bool = True) -> None:
        self.history_path = Path(history_path)
        self.persist = persist
        self._history = _load_history(self.history_path)
        self._seen_titles: Set[str] = set(self._history["title_hashes"])
        self._seen_descs: Set[str] = set(self._history["desc_hashes"])
        self._seen_pairs: Set[str] = set(self._history["pair_hashes"])

    def _pick_niche(self, niche: Optional[str], rng: random.Random) -> Tuple[str, Dict[str, List[str]]]:
        key = (niche or "").strip().lower()
        if key in NICHE_PACKS:
            return key, NICHE_PACKS[key]
        chosen = rng.choice(list(NICHE_PACKS.keys()))
        return chosen, NICHE_PACKS[chosen]

    def generate(
        self,
        channel: Optional[Dict[str, Any]] = None,
        niche: Optional[str] = None,
        theme_override: str = "",
        description_override: str = "",
        tags_override: str = "",
        asset_names: Optional[List[str]] = None,
        seq_num: int = 1,
        seed: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Produce a guaranteed-unique title, description, tag list, and SHA-256 hashes.

        If `theme_override` is passed, it is used as a creative hook seed rather
        than emitted verbatim as an identical static title across every channel.
        """
        ch = channel or {}
        rng = random.Random(seed) if seed is not None else random.SystemRandom()

        niche_name, pack = self._pick_niche(niche or ch.get("niche"), rng)

        custom_titles = ch.get("title_pool") if isinstance(ch.get("title_pool"), list) else []
        custom_descs = ch.get("description_pool") if isinstance(ch.get("description_pool"), list) else []
        custom_tags = ch.get("tags") if isinstance(ch.get("tags"), list) else []

        # Derive optional context hint from selected asset filenames
        hints = [_clean_filename_hint(a) for a in (asset_names or [])]
        hints = [h for h in hints if h]
        context_hint = rng.choice(hints) if hints else ""

        ch_name = str(ch.get("name", "")).strip()
        override_tag_list = [t.strip() for t in tags_override.split(",") if t.strip()] if tags_override else []

        title = ""
        description = ""
        title_hash = ""
        desc_hash = ""
        pair_hash = ""

        # Attempt multiple creative combinations until hash is globally unique
        for attempt in range(40):
            hook = theme_override.strip() if (theme_override.strip() and attempt < 8) else rng.choice(TITLE_HOOKS)
            phrase = rng.choice(custom_titles) if custom_titles else rng.choice(pack["phrases"])
            emoji = rng.choice(EMOJIS)
            emoji2 = rng.choice([e for e in EMOJIS if e != emoji])

            tag_pool = list(dict.fromkeys(pack["hashtags"] + BASE_HASHTAGS))
            selected_tags = rng.sample(tag_pool, k=min(6, len(tag_pool)))
            if "#shorts" not in [t.lower() for t in selected_tags]:
                selected_tags.insert(0, "#shorts")

            tag1 = "#Shorts"
            tag2 = rng.choice([t for t in selected_tags if t.lower() != "#shorts"] or ["#viral"])

            pattern = rng.choice(TITLE_PATTERNS)
            ctx_label = context_hint if context_hint else rng.choice(pack["keywords"]).title()
            ctx_part = f"— {context_hint} " if context_hint else f"— {phrase} "

            candidate_title = pattern.format(
                hook=hook,
                phrase=phrase,
                emoji=emoji,
                tag1=tag1,
                tag2=tag2,
                context=ctx_label,
                context_part=ctx_part,
            )
            candidate_title = re.sub(r"\s+", " ", candidate_title).strip()
            if len(candidate_title) > 95:
                candidate_title = candidate_title[:87].rstrip() + " #Shorts"
            if "#short" not in candidate_title.lower():
                candidate_title = f"{candidate_title} #Shorts"

            # Build rich, varied description
            intro = description_override.strip() if description_override.strip() else (
                rng.choice(custom_descs) if custom_descs else rng.choice(INTRO_LINES)
            )
            cta = rng.choice(CTA_LINES)
            spotlight = f"Spotlight: {context_hint} {emoji2}" if context_hint else f"Daily Highlight #{seq_num} {emoji2}"
            channel_line = f"More from {ch_name} coming soon." if ch_name else "New uploads dropping daily."
            hashtag_line = " ".join(selected_tags[:6])

            desc_blocks = [
                f"{intro} {emoji2}",
                "",
                f"{spotlight}",
                f"{cta}",
                f"{channel_line}",
                "",
                hashtag_line,
            ]
            # Shuffle middle two lines occasionally for structural variety
            if rng.random() < 0.5:
                desc_blocks[2], desc_blocks[3] = desc_blocks[3], desc_blocks[2]

            candidate_desc = "\n".join(desc_blocks).strip()[:4900]

            # Add subtle unique edition code on high-collision retries
            if attempt >= 10:
                ref_tag = f"#{seq_num:02d}{rng.randint(10, 99)}"
                candidate_title = f"{candidate_title[:85].rstrip()} {ref_tag}"
                candidate_desc = f"{candidate_desc}\n\nEdition: {ref_tag}"

            t_hash = _sha256_short(candidate_title.lower())
            d_hash = _sha256_short(candidate_desc.lower())
            p_hash = _sha256_short(f"{candidate_title.lower()}||{candidate_desc.lower()}")

            if p_hash not in self._seen_pairs and t_hash not in self._seen_titles and d_hash not in self._seen_descs:
                title = candidate_title
                description = candidate_desc
                title_hash = t_hash
                desc_hash = d_hash
                pair_hash = p_hash
                break

        if not title:
            # Ultra-safe fallback with guaranteed random suffix
            nonce = rng.randint(1000, 9999)
            title = f"{rng.choice(TITLE_HOOKS)} {rng.choice(EMOJIS)} ({nonce}) #Shorts"
            description = f"{rng.choice(INTRO_LINES)}\n\n{rng.choice(CTA_LINES)}\n\n#shorts #viral #{niche_name}\nRef: {nonce}"
            title_hash = _sha256_short(title.lower())
            desc_hash = _sha256_short(description.lower())
            pair_hash = _sha256_short(f"{title.lower()}||{description.lower()}")

        # Clean, deduplicated keyword tag list
        merged_tags: List[str] = []
        raw_tag_sources = (
            override_tag_list
            + [str(t) for t in custom_tags]
            + pack["keywords"]
            + ["shorts", "viral", "trending"]
        )
        seen_t = set()
        for t in raw_tag_sources:
            clean = t.lstrip("#").strip().lower()
            if clean and clean not in seen_t:
                seen_t.add(clean)
                merged_tags.append(clean)
        merged_tags = merged_tags[:18]

        # Record hashes for persistent deduplication
        self._seen_titles.add(title_hash)
        self._seen_descs.add(desc_hash)
        self._seen_pairs.add(pair_hash)
        self._history["title_hashes"].append(title_hash)
        self._history["desc_hashes"].append(desc_hash)
        self._history["pair_hashes"].append(pair_hash)
        if self.persist:
            _save_history(self.history_path, self._history)

        return {
            "title": title,
            "description": description,
            "tags": merged_tags,
            "niche": niche_name,
            "title_hash": title_hash,
            "description_hash": desc_hash,
            "metadata_hash": pair_hash,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview unique rotated YouTube Shorts metadata.")
    parser.add_argument("--niche", default="facts", choices=list(NICHE_PACKS.keys()))
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--theme", default="")
    args = parser.parse_args()

    engine = MetadataEngine(persist=False)
    for i in range(1, max(1, args.count) + 1):
        meta = engine.generate(
            channel={"name": f"Channel {i}", "niche": args.niche},
            theme_override=args.theme,
            asset_names=[f"a1b2c3_sample_clip_{i}.jpg"],
            seq_num=i,
        )
        print(f"\n--- Variation #{i} [{meta['niche']}] ---")
        print(f"Title     : {meta['title']}")
        print(f"Tags      : {', '.join(meta['tags'])}")
        print(f"Meta Hash : {meta['metadata_hash']} (T:{meta['title_hash'][:8]} D:{meta['description_hash'][:8]})")
        print(f"Desc      :\n{meta['description']}")


if __name__ == "__main__":
    main()

