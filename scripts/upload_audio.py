#!/usr/bin/env python3
"""Copy the audio in episodes/<show>/ to the Cloudflare R2 bucket, then check it.

Usage: upload_audio.py            (reads the settings below from the environment)

- R2_ENDPOINT, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY: saved as repository
  secrets in GitHub. The key works only for the bucket.
- Each file goes to episodes/<filename>, the path the feeds use. Only new or
  changed files are sent. Nothing in the bucket is ever deleted.
- Only files that build_feed.py says are in the bucket are sent. Each is then
  requested from its public address, so a feed never points at audio that
  doesn't play.
"""
import hashlib
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlsplit

import boto3
from botocore.config import Config

from build_feed import AUDIO_BASE_URL, AUDIO_TYPES, EPISODES_DIR, in_bucket
from opening_sound import publish_copy

BUCKET = os.environ.get("R2_BUCKET", "podcast-audio")


def client():
    # The dashboard shows the address with or without the bucket name at the end.
    parts = urlsplit(os.environ["R2_ENDPOINT"].strip())
    return boto3.client(
        "s3",
        endpoint_url=f"{parts.scheme}://{parts.netloc}",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"].strip(),
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"].strip(),
        region_name="auto",
        config=Config(
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 5, "mode": "standard"},
        ),
    )


def check(path) -> str | None:
    """Ask the public address for the start of the file, as a player does."""
    url = f"{AUDIO_BASE_URL}/episodes/{quote(path.name)}"
    req = urllib.request.Request(
        url, headers={"Range": "bytes=0-99", "User-Agent": "podcast-feed-check/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            size = res.headers.get("Content-Range", "").rpartition("/")[2]
            kind = res.headers.get("Content-Type", "")
            if res.status != 206 or size != str(path.stat().st_size):
                return f"{url}: status {res.status}, size {size or 'unknown'}"
            if kind != AUDIO_TYPES[path.suffix.lower()]:
                return f"{url}: type {kind}"
    except OSError as err:
        return f"{url}: {err}"
    return None


def main() -> int:
    files = [p for p in sorted(EPISODES_DIR.glob("*/*"))
             if p.is_file() and p.suffix.lower() in AUDIO_TYPES and in_bucket(p.name)]
    files = [publish_copy(p)[0] for p in files]  # with the opening bell in front
    s3 = client()
    have = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="episodes/"):
        for obj in page.get("Contents", []):
            have[obj["Key"]] = obj["ETag"].strip('"')

    def send(path) -> bool:
        data = path.read_bytes()
        key = f"episodes/{path.name}"
        if have.get(key) == hashlib.md5(data).hexdigest():
            return False
        s3.put_object(Bucket=BUCKET, Key=key, Body=data,
                      ContentType=AUDIO_TYPES[path.suffix.lower()],
                      CacheControl="public, max-age=300")
        return True

    with ThreadPoolExecutor(4) as pool:
        sent = sum(pool.map(send, files))
    print(f"Sent {sent} of {len(files)} audio files; the rest were already there.")

    with ThreadPoolExecutor(8) as pool:
        problems = [m for m in pool.map(check, files) if m]
    if problems:
        # Cloudflare may still serve a just-replaced file from its cache, which
        # keeps each one for 5 minutes (CacheControl above). Look again after that.
        print(f"{len(problems)} not up to date yet; checking again in 5.5 minutes.", flush=True)
        time.sleep(330)
        with ThreadPoolExecutor(8) as pool:
            problems = [m for m in pool.map(check, files) if m]
    for m in problems:
        print(f"Error: {m}")
    print(f"Checked {len(files)} public addresses, {len(problems)} with problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
