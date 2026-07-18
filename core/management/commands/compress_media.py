"""
compress_media: analyze and compress hero/about background videos.

Dry-run by default: prints a table of every video with a verdict: what will
be compressed and WHY (oversized resolution, audio track, bitrate too high,
not streaming-optimized) or why it's being skipped (already optimal, file
missing). Run with --apply to actually re-encode.

Safety:
  * Originals are backed up to media_backup_originals/ before the first change.
  * Encoding writes to a temp file and atomically replaces the original, so the
    live site keeps serving the old file until the new one is complete.
  * If a re-encode comes out LARGER than the original, the original is kept and
    the file is reported as "already optimally compressed".

Targets: desktop videos capped at 1080p, HeroVideo rows marked "Mobile only"
capped at 720p. Audio is always stripped (hero videos play muted).

Usage:
    python manage.py compress_media              # report only
    python manage.py compress_media --apply      # re-encode what the report lists
    python manage.py compress_media --apply --max-height 720 --crf 30
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

# Rough "good enough" total-bitrate ceilings (kbps) per resolution tier for a
# muted background loop. Files already at/below ~15% over target are skipped.
_TARGET_KBPS = [(480, 900), (720, 1700), (1080, 3000)]

VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v"}


def _target_kbps(height):
    for h, kbps in _TARGET_KBPS:
        if height <= h:
            return kbps
    return _TARGET_KBPS[-1][1]


def _ffprobe(path):
    """Return (width, height, duration_s, total_kbps, has_audio, vcodec) or None."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=60,
        )
        if out.returncode != 0:
            return None
        data = json.loads(out.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None

    vstream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not vstream:
        return None
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    fmt      = data.get("format", {})
    duration = float(fmt.get("duration") or 0)
    size     = int(fmt.get("size") or 0)
    kbps     = (size * 8 / 1000 / duration) if duration else 0
    return (
        int(vstream.get("width") or 0),
        int(vstream.get("height") or 0),
        duration, kbps, has_audio,
        vstream.get("codec_name") or "?",
    )


def _is_faststart(path):
    """True if the moov atom precedes mdat (video can start before full download)."""
    try:
        head = Path(path).read_bytes()[:262144]  # moov header lives early if faststart
        moov, mdat = head.find(b"moov"), head.find(b"mdat")
        if moov == -1:
            return False          # moov not in first 256KB -> almost certainly at end
        return mdat == -1 or moov < mdat
    except OSError:
        return False


class Command(BaseCommand):
    help = "Analyze hero/about videos; report what can be compressed and why. --apply to re-encode."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true",
                            help="Actually re-encode (default is a dry-run report).")
        parser.add_argument("--max-height", type=int, default=1080,
                            help="Resolution cap for desktop videos (default 1080).")
        parser.add_argument("--crf", type=int, default=27,
                            help="x264 quality, lower = better/bigger (default 27).")

    def handle(self, *args, **opts):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            raise CommandError(
                "ffmpeg/ffprobe not found on PATH. Install ffmpeg first "
                "(e.g. `winget install ffmpeg` / `apt install ffmpeg`)."
            )

        from core.models import HeroVideo

        media_root = Path(settings.MEDIA_ROOT)
        backup_root = media_root.parent / "media_backup_originals"

        # Per-file resolution caps from DB rows: "Mobile only" videos get 720p.
        mobile_names = set()
        referenced = set()
        for hv in HeroVideo.objects.all():
            if not hv.video:
                continue
            referenced.add(os.path.basename(hv.video.name))
            if hv.device == "mobile":
                mobile_names.add(os.path.basename(hv.video.name))

        candidates = []
        for folder in ("hero/videos", "about"):
            d = media_root / folder
            if d.is_dir():
                candidates += sorted(
                    p for p in d.iterdir()
                    if p.is_file() and p.suffix.lower() in VIDEO_EXTS
                )
        if not candidates:
            self.stdout.write("No videos found under media/hero/videos or media/about.")
            return

        plan = []      # (path, cap, reasons)
        max_h = opts["max_height"]

        self.stdout.write("")
        for path in candidates:
            rel   = path.relative_to(media_root)
            size_mb = path.stat().st_size / 1024 / 1024
            probe = _ffprobe(path)
            label = f"{rel}  [{size_mb:.2f}MB]"

            if probe is None:
                self.stdout.write(self.style.ERROR(
                    f"SKIP  {label}: unreadable/corrupt (ffprobe failed); replace this file"))
                continue

            w, h, dur, kbps, has_audio, vcodec = probe
            cap = 720 if path.name in mobile_names else max_h
            target = _target_kbps(min(h, cap))

            reasons = []
            if h > cap:
                reasons.append(f"downscale {h}p->{cap}p")
            if has_audio:
                reasons.append("strip audio (hero plays muted)")
            if kbps > target * 1.15:
                reasons.append(f"bitrate {kbps/1000:.1f}Mbps -> ~{target/1000:.1f}Mbps")
            if not _is_faststart(path):
                reasons.append("move index to front (faststart: play while downloading)")

            note = "" if path.name in referenced or "about" in str(rel) else "  (not linked to any Hero Video row)"

            if reasons:
                plan.append((path, cap, reasons))
                self.stdout.write(self.style.WARNING(
                    f"COMPRESS  {label} {w}x{h} {vcodec} {dur:.0f}s: " + "; ".join(reasons) + note))
            else:
                self.stdout.write(self.style.SUCCESS(
                    f"OK        {label} {w}x{h}: already optimal "
                    f"(<={cap}p, no audio, {kbps/1000:.1f}Mbps <= target, faststart)" + note))

        if not plan:
            self.stdout.write(self.style.SUCCESS("\nEverything is already optimally compressed."))
            return

        if not opts["apply"]:
            self.stdout.write(
                f"\n{len(plan)} file(s) would be compressed. "
                "Re-run with --apply to do it (originals are backed up first)."
            )
            return

        # ── APPLY ────────────────────────────────────────────────────────────
        self.stdout.write("")
        saved_total = 0
        for path, cap, _reasons in plan:
            rel = path.relative_to(media_root)
            backup = backup_root / rel
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                shutil.copy2(path, backup)

            tmp = path.with_suffix(path.suffix + ".tmp.mp4")
            cmd = [
                "ffmpeg", "-y", "-v", "error", "-i", str(path),
                "-vf", f"scale='min({round(cap * 16 / 9)},iw)':'min({cap},ih)'"
                       ":force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-c:v", "libx264", "-crf", str(opts["crf"]), "-preset", "medium",
                "-movflags", "+faststart", "-an", str(tmp),
            ]
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
            except subprocess.TimeoutExpired:
                tmp.unlink(missing_ok=True)
                self.stdout.write(self.style.ERROR(f"FAILED    {rel}: encode timed out, original kept"))
                continue
            if res.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
                tmp.unlink(missing_ok=True)
                err = (res.stderr or "").strip().splitlines()
                self.stdout.write(self.style.ERROR(
                    f"FAILED    {rel}: {err[-1] if err else 'ffmpeg error'}; original kept"))
                continue

            old, new = path.stat().st_size, tmp.stat().st_size
            if new >= old:
                tmp.unlink()
                self.stdout.write(
                    f"KEPT      {rel}: re-encode came out larger "
                    f"({new/1048576:.2f}MB ≥ {old/1048576:.2f}MB): already optimally compressed")
                continue

            os.replace(tmp, path)  # atomic: the site never serves a half-written file
            saved_total += old - new
            self.stdout.write(self.style.SUCCESS(
                f"DONE      {rel}  {old/1048576:.2f}MB -> {new/1048576:.2f}MB"))

        self.stdout.write(self.style.SUCCESS(
            f"\nSaved {saved_total/1048576:.1f}MB. Originals in {backup_root.name}/. "
            "Re-run without --apply any time to audit."
        ))
