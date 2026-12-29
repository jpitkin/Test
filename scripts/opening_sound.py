"""Put the opening bell in front of each episode, so a listener hears where a new
one starts.

The files in episodes/ stay as recorded, WITHOUT the bell. Each build makes the
published copies in _audio/, so a recording never gets the bell twice, and
changing or removing it means changing only sounds/ or this file.

Nothing is re-encoded: the bell's MP3 frames go in front of the recording's own.
That works only when both have the same sample rate, channels and bitrate, so
sounds/ holds one bell for each format in use (bell-<rate>-<n>ch-<kbps>k.mp3).
"""
import re
from pathlib import Path

SOUNDS_DIR = Path("sounds")
OUT_DIR = Path("_audio")
BITRATES = {  # Layer III, kbps
    1: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


def frame(data, at):
    """(size, sample rate, channels, kbps, samples, side info size) of the frame at `at`."""
    h = data[at:at + 4]
    if len(h) < 4 or h[0] != 0xFF or h[1] & 0xE0 != 0xE0 or (h[1] >> 1) & 3 != 1:
        return None
    version, br, sr = (h[1] >> 3) & 3, h[2] >> 4, (h[2] >> 2) & 3
    if version == 1 or br in (0, 15) or sr == 3:
        return None
    v1 = version == 3
    rate, kbps = RATES[version][sr], BITRATES[1 if v1 else 2][br]
    ch = 1 if h[3] >> 6 == 3 else 2
    size = (144 if v1 else 72) * kbps * 1000 // rate + ((h[2] >> 1) & 1)
    side = (17 if ch == 1 else 32) if v1 else (9 if ch == 1 else 17)
    return size, rate, ch, kbps, 1152 if v1 else 576, side


def add_bell(data):
    """(MP3 with the bell in front, seconds added), or None if no bell fits its format."""
    start = 0
    if data[:3] == b"ID3":
        size = data[6] << 21 | data[7] << 14 | data[8] << 7 | data[9]
        start = 10 + size + (10 if data[5] & 0x10 else 0)
    first = frame(data, start)
    if not first:
        return None
    size, rate, ch, _, samples, side = first
    # An "Info"/"Xing" frame at the start holds the length, not sound.
    tag = start + 4 + side
    has_info = data[tag:tag + 4] in (b"Info", b"Xing")
    sound_at = start + size if has_info else start
    sound = frame(data, sound_at)
    if not sound:
        return None
    bell_file = SOUNDS_DIR / f"bell-{rate}-{ch}ch-{sound[3]}k.mp3"
    if not bell_file.is_file():
        return None
    bell = bell_file.read_bytes()
    count = at = 0
    while at < len(bell):
        at += frame(bell, at)[0]
        count += 1
    info = bytearray(data[start:sound_at])
    if has_info:  # correct the frame and byte counts, which players show as the length
        pos, flags = 4 + side + 8, info[4 + side + 7]
        for bit, extra in ((1, count), (2, len(bell))):
            if flags & bit:
                old = int.from_bytes(info[pos:pos + 4], "big")
                info[pos:pos + 4] = (old + extra).to_bytes(4, "big")
                pos += 4
    return data[:start] + bytes(info) + bell + data[sound_at:], count * samples / rate


def publish_copy(path):
    """(the file to publish, seconds added before the recording)."""
    made = add_bell(path.read_bytes()) if path.suffix.lower() == ".mp3" else None
    if made is None:
        print(f"Warning: {path} has no opening bell: sounds/ has none in its format.")
        return path, 0.0
    OUT_DIR.mkdir(exist_ok=True)
    out = OUT_DIR / path.name
    out.write_bytes(made[0])
    return out, made[1]


def shift_srt(text, seconds):
    """Move every time in a transcript later by `seconds`."""
    def later(m):
        h, mnt, s, ms = map(int, m.groups())
        t = ((h * 60 + mnt) * 60 + s) * 1000 + ms + round(seconds * 1000)
        return f"{t // 3600000:02d}:{t // 60000 % 60:02d}:{t // 1000 % 60:02d},{t % 1000:03d}"
    return "\n".join(
        re.sub(r"(\d+):(\d\d):(\d\d),(\d{3})", later, line) if " --> " in line else line
        for line in text.split("\n"))
