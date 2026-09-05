"""
python manage.py setup_roles

Creates/updates the "Shop Staff" permission group with a SAFE preset so the owner
can hand a created user limited admin access in one click — without hand-picking
permissions and accidentally granting the sensitive ones.

The preset itself lives in core/roles.py (shared with the post_migrate hook that
keeps it self-healing on every deploy). This command is just a manual trigger +
a readable report.

After running, in admin: create the user -> tick "Staff status", leave
"Superuser status" OFF -> add them to the "Shop Staff" group. Done.
"""

from django.core.management.base import BaseCommand

from core.roles import sync_shop_staff_group, SENSITIVE_NEVER


class Command(BaseCommand):
    help = "Create/refresh the safe 'Shop Staff' admin permission group."

    def handle(self, *args, **opts):
        group, count, skipped = sync_shop_staff_group()

        self.stdout.write(self.style.SUCCESS(
            f"Synced group 'Shop Staff' with {count} permissions "
            f"(view/add/change, no delete)."))
        if skipped:
            self.stdout.write(f"  skipped (not found, harmless): {', '.join(skipped)}")
        self.stdout.write(self.style.MIGRATE_HEADING(
            "  Sensitive models intentionally excluded and hidden from this group:"))
        self.stdout.write("    " + ", ".join(SENSITIVE_NEVER))
        self.stdout.write(
            "\nNext: in admin create the user, tick 'Staff status', leave "
            "'Superuser status' OFF, add them to the 'Shop Staff' group.")
