"""
python manage.py cleanup_media

Scans every file in MEDIA_ROOT, compares against all file/image fields in the
database, moves any unreferenced file into MEDIA_ROOT/_unused/, then removes
all empty directories so the media tree stays clean.

Safe to run multiple times.
"""
import os
import shutil
from django.core.management.base import BaseCommand
from django.conf import settings
from core.models import SiteSettings, HeroPhoto, HeroVideo, Product


class Command(BaseCommand):
    help = "Move unreferenced media files to media/_unused/ and prune empty dirs"

    def handle(self, *args, **options):
        media_root = str(settings.MEDIA_ROOT)
        unused_dir = os.path.join(media_root, "_unused")
        os.makedirs(unused_dir, exist_ok=True)

        # ── Collect every path currently in the DB ───────────────────────────
        referenced = set()

        for s in SiteSettings.objects.all():
            for f in (s.logo, s.favicon, s.hero_image):
                if f:
                    referenced.add(f.name)

        for obj in HeroPhoto.objects.all():
            if obj.photo:
                referenced.add(obj.photo.name)

        for obj in HeroVideo.objects.all():
            if obj.video:
                referenced.add(obj.video.name)

        for obj in Product.objects.all():
            if obj.image:
                referenced.add(obj.image.name)

        self.stdout.write(f"  DB references: {len(referenced)} file(s)")

        # ── Walk media root and move orphans ─────────────────────────────────
        moved = 0
        skipped = 0

        for dirpath, dirnames, filenames in os.walk(media_root):
            dirnames[:] = [d for d in dirnames if d != "_unused"]

            for filename in filenames:
                abs_path = os.path.join(dirpath, filename)
                rel_path = os.path.relpath(abs_path, media_root).replace("\\", "/")

                if rel_path in referenced:
                    skipped += 1
                    continue

                dest_dir = os.path.join(unused_dir, os.path.dirname(rel_path))
                os.makedirs(dest_dir, exist_ok=True)
                dest_path = os.path.join(dest_dir, filename)

                if os.path.exists(dest_path):
                    base, ext = os.path.splitext(filename)
                    counter = 1
                    while os.path.exists(dest_path):
                        dest_path = os.path.join(dest_dir, f"{base}_{counter}{ext}")
                        counter += 1

                shutil.move(abs_path, dest_path)
                self.stdout.write(f"  MOVED  {rel_path}")
                moved += 1

        # ── Prune all empty directories (deepest first) ───────────────────────
        pruned = 0
        for dirpath, dirnames, filenames in os.walk(media_root, topdown=False):
            if dirpath == media_root:
                continue
            if not os.listdir(dirpath):
                os.rmdir(dirpath)
                self.stdout.write(f"  PRUNED {os.path.relpath(dirpath, media_root)}")
                pruned += 1

        # Remove _unused/ itself if it ended up empty
        if os.path.isdir(unused_dir) and not os.listdir(unused_dir):
            os.rmdir(unused_dir)
            pruned += 1

        self.stdout.write(self.style.SUCCESS(
            f"\nDone — {moved} orphan(s) moved, {skipped} active file(s) untouched, "
            f"{pruned} empty dir(s) removed."
        ))
