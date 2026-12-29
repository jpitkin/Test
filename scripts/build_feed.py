#!/usr/bin/env python3
"""Build one podcast RSS feed per show folder in episodes/.

Usage: build_feed.py <base_url> <output_dir>

- Each show in SHOWS gets <folder>.xml from the files in episodes/<folder>/.
- Each file's GUID and web address come from its filename, not its folder, so
  moving a file between shows never changes the episode's identity. Filenames
  must therefore be unique across all the shows.
- Each file's publish date is the date it was first committed to git,
  so dates stay stable too, even after a move. (Needs a full clone:
  fetch-depth 0.)
- Title comes from the ID3 title tag if present, else the filename.
- Optional files next to an audio file, with the same name: <name>.html is
  the episode's description, and <name>.srt is its timed transcript.
- Each published copy opens with a bell (opening_sound.py); its length and
  transcript times include it.
"""
import hashlib
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from opening_sound import publish_copy, shift_srt

try:
    from mutagen import File as MutagenFile
except ImportError:  # feed still works without durations/tags
    MutagenFile = None

SHOWS = {  # folder in episodes/ -> (title, description)
    "today-i-will": ("Today I Will", "Short books from Today I Will."),
    "revised-for-clarity": (
        "Revised for Clarity", "Articles from revisedforclarity.com."),
    "custom-books": ("Custom Books", "Custom books and other narrations."),
}
FEED_AUTHOR = "John"
EPISODES_DIR = Path("episodes")
# Audio is served from a Cloudflare R2 bucket (scripts/upload_audio.py fills it).
# IN_BUCKET lists the filenames that the feeds take from there; None means all.
AUDIO_BASE_URL = "https://audio.revisedforclarity.com"
IN_BUCKET = None
AUDIO_TYPES = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".m4b": "audio/mp4",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
}


def in_bucket(filename: str) -> bool:
    return IN_BUCKET is None or filename in IN_BUCKET


def first_commit_date(path: Path) -> datetime:
    """Date the file was first added to git; falls back to file mtime."""
    try:
        out = subprocess.run(
            ["git", "log", "--follow", "-M100%", "--diff-filter=A",
             "--format=%aI", "--", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout.split()
        if out:
            return datetime.fromisoformat(out[-1])
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)


def read_tags(path: Path):
    """Return (title, duration_seconds) from the file's tags, if readable."""
    title, duration = None, None
    if MutagenFile is not None:
        try:
            easy = MutagenFile(path, easy=True)
            if easy is not None:
                if easy.tags and easy.tags.get("title"):
                    title = str(easy.tags["title"][0]).strip() or None
                if getattr(easy, "info", None) and easy.info.length:
                    duration = int(round(easy.info.length))
        except Exception:
            pass
    return title, duration


def fmt_duration(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}"


def load_episode(path: Path, base_url: str) -> dict:
    audio, added = publish_copy(path)  # with the opening bell in front
    title, duration = read_tags(audio)
    notes, transcript = path.with_suffix(".html"), path.with_suffix(".srt")
    return {
        "path": path,
        "audio": audio,
        "added": added,
        "title": title or path.stem.replace("_", " ").replace("-", " ").strip(),
        "duration": duration,
        "date": first_commit_date(path),
        "guid": "claude-audio-" + hashlib.sha1(path.name.encode()).hexdigest(),
        "url": f"{AUDIO_BASE_URL if in_bucket(path.name) else base_url}/episodes/{quote(path.name)}",
        "size": audio.stat().st_size,
        "type": AUDIO_TYPES[path.suffix.lower()],
        "description": notes.read_text(encoding="utf-8").strip() if notes.is_file() else None,
        "transcript": transcript if transcript.is_file() else None,
        "transcript_url": f"{base_url}/episodes/{quote(transcript.name)}",
    }


def render_feed(title: str, description: str, base_url: str, episodes: list) -> str:
    episodes = sorted(
        episodes, key=lambda e: (e["date"], e["path"].name), reverse=True)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" '
        'xmlns:podcast="https://podcastindex.org/namespace/1.0">',
        "<channel>",
        f"<title>{escape(title)}</title>",
        f"<link>{escape(base_url)}/</link>",
        f"<description>{escape(description)}</description>",
        "<language>en-us</language>",
        f"<lastBuildDate>{format_datetime(datetime.now(timezone.utc))}</lastBuildDate>",
        f"<itunes:author>{escape(FEED_AUTHOR)}</itunes:author>",
        "<itunes:block>Yes</itunes:block>",
    ]
    for e in episodes:
        lines += [
            "<item>",
            f"<title>{escape(e['title'])}</title>",
            f"<guid isPermaLink=\"false\">{e['guid']}</guid>",
            f"<pubDate>{format_datetime(e['date'])}</pubDate>",
            f"<enclosure url=\"{escape(e['url'], {chr(34): '&quot;'})}\" "
            f"length=\"{e['size']}\" type=\"{e['type']}\"/>",
        ]
        if e["description"]:
            lines.append(f"<description>{escape(e['description'])}</description>")
        if e["transcript"]:
            lines.append(
                f"<podcast:transcript url=\"{escape(e['transcript_url'], {chr(34): '&quot;'})}\" "
                "type=\"application/x-subrip\" language=\"en\"/>")
        if e["duration"]:
            lines.append(f"<itunes:duration>{fmt_duration(e['duration'])}</itunes:duration>")
        lines.append("</item>")
    lines += ["</channel>", "</rss>", ""]
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    base_url = sys.argv[1].rstrip("/")
    out_dir = Path(sys.argv[2])
    out_eps = out_dir / "episodes"
    out_eps.mkdir(parents=True, exist_ok=True)

    shows = {name: [] for name in SHOWS}
    seen = {}
    for p in sorted(EPISODES_DIR.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in AUDIO_TYPES:
            continue
        show = p.parent.name if p.parent.parent == EPISODES_DIR else None
        if show not in SHOWS:
            print(f"Error: {p} is not in a show folder. Move it to one of: "
                  + ", ".join(f"{EPISODES_DIR}/{name}/" for name in SHOWS))
            return 1
        if p.name in seen:
            print(f"Error: {p} has the same filename as {seen[p.name]}. Rename the new one.")
            return 1
        seen[p.name] = p
        episode = load_episode(p, base_url)
        shows[show].append(episode)
        if not in_bucket(p.name):
            shutil.copy2(episode["audio"], out_eps / p.name)
        if episode["transcript"]:
            text = episode["transcript"].read_text(encoding="utf-8")
            (out_eps / episode["transcript"].name).write_text(
                shift_srt(text, episode["added"]), encoding="utf-8")

    feeds = [(f"{name}.xml", *SHOWS[name], shows[name]) for name in SHOWS]

    links = []
    for filename, title, description, episodes in feeds:
        (out_dir / filename).write_text(
            render_feed(title, description, base_url, episodes), encoding="utf-8")
        links.append(f"<li>{escape(title)}: {len(episodes)} episode(s). "
                     f"<a href=\"{filename}\">{filename}</a></li>")
        print(f"Built {base_url}/{filename} with {len(episodes)} episode(s)")
    (out_dir / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><meta name=robots content=noindex>"
        "<title>Audio feeds</title><ul>" + "".join(links) + "</ul>\n",
        encoding="utf-8",
    )
    (out_dir / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
