"""
python manage.py setup_roles

Creates/updates a "Shop Staff" permission group with a SAFE preset so the owner
can hand a created user limited admin access in one click — without hand-picking
permissions and accidentally granting the sensitive ones.

Shop Staff can view/add/change the day-to-day shop models (products, badges,
categories, extras, orders, promo codes, and basic content). They CANNOT delete
anything, and they never even SEE the sensitive models:

    Site Settings (holds the Gmail app password), SMS Settings (API token),
    One-Time Passwords, Error Logs, Users, Groups, User Profiles, Delivery
    Zones, Feedback, Contact Messages.

The custom admin already hides any model a user has no permission for, so those
stay invisible to Shop Staff automatically.

Idempotent and safe: unknown permissions are skipped, never fails a deploy.
After running, in admin: create the user -> tick "Staff status", leave
"Superuser status" OFF -> add them to the "Shop Staff" group. Done.
"""

from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, Permission


# (model_name, [actions]) — 'view','add','change'. Deliberately NO 'delete'.
SAFE = [
    # STORE — the day-to-day
    ("product",      ["view", "add", "change"]),
    ("productbadge", ["view", "add", "change"]),
    ("category",     ["view", "add", "change"]),
    ("pricingextra", ["view", "add", "change"]),
    ("order",        ["view", "change"]),           # change status; not add/delete
    ("promocode",    ["view", "add", "change"]),
    # CONTENT — low-risk marketing
    ("herophoto",    ["view", "add", "change"]),
    ("herovideo",    ["view", "add", "change"]),
    ("howstep",      ["view", "add", "change"]),
    ("testimonial",  ["view", "add", "change"]),
    ("faqitem",      ["view", "add", "change"]),
    ("aboutpage",    ["view", "change"]),
    ("deliveryinfo", ["view", "change"]),
    ("contactpage",  ["view", "change"]),
    ("policypage",   ["view", "change"]),
    ("footerlink",   ["view", "add", "change"]),
    # LOCATIONS
    ("branch",       ["view", "add", "change"]),
    ("branchdetail", ["view", "add", "change"]),
]

# Never grant these to Shop Staff — spelled out so the intent is auditable.
SENSITIVE_NEVER = [
    "sitesettings", "smssettings", "otp", "errorlog",
    "user", "group", "userprofile", "deliveryzone",
    "feedbacksubmission", "contactmessage", "vacancypage",
]


class Command(BaseCommand):
    help = "Create/refresh the safe 'Shop Staff' admin permission group."

    def handle(self, *args, **opts):
        group, created = Group.objects.get_or_create(name="Shop Staff")

        wanted = []
        skipped = []
        for model, actions in SAFE:
            for action in actions:
                codename = f"{action}_{model}"
                perm = Permission.objects.filter(
                    content_type__app_label="core", codename=codename).first()
                if perm:
                    wanted.append(perm)
                else:
                    skipped.append(codename)  # model/action not present — skip, never fail

        # set() replaces the whole list, so re-running always converges to the
        # exact safe preset (drops anything added by hand in the meantime).
        group.permissions.set(wanted)

        self.stdout.write(self.style.SUCCESS(
            f"{'Created' if created else 'Updated'} group 'Shop Staff' "
            f"with {len(wanted)} permissions (view/add/change, no delete)."))
        if skipped:
            self.stdout.write(f"  skipped (not found, harmless): {', '.join(skipped)}")
        self.stdout.write(self.style.MIGRATE_HEADING(
            "  Sensitive models intentionally excluded and hidden from this group:"))
        self.stdout.write("    " + ", ".join(SENSITIVE_NEVER))
        self.stdout.write(
            "\nNext: in admin create the user, tick 'Staff status', leave "
            "'Superuser status' OFF, add them to the 'Shop Staff' group.")
