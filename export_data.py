"""
Export all site data to data.json.

Usage:
    python export_data.py

Works on Windows (UTF-8 / emoji safe) and Linux.
Output file: data.json in the project root.
"""
import io
import os
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "falfruit.settings")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import django
django.setup()

from django.core.management import call_command

buf = io.StringIO()
call_command(
    "dumpdata",
    "--natural-foreign",
    "--natural-primary",
    "--indent", "2",
    "--exclude", "contenttypes",
    "--exclude", "auth.permission",
    "--exclude", "sessions.session",
    "--exclude", "admin.logentry",
    stdout=buf,
)

out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
with open(out_path, "w", encoding="utf-8") as f:
    f.write(buf.getvalue())

print(f"Exported to {out_path}")
