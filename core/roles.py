"""
Single source of truth for the "Shop Staff" permission preset.

Used by BOTH:
  - `manage.py setup_roles` (manual refresh), and
  - the post_migrate hook in apps.py (auto self-heal on every deploy).

Why this exists: the old post_migrate hook granted EVERY core permission
directly to EVERY non-superuser staff account on every migrate. That silently
re-elevated hand-limited accounts (e.g. `admin`) back to full access on each
deploy, and it bypassed the admin so nothing showed in the action log. The fix
is to maintain a curated GROUP instead of force-feeding individual users.

Shop Staff can view/add/change day-to-day shop models — never delete, and never
even SEE the sensitive ones (Site Settings holds the Gmail app password, SMS
Settings holds the API token, plus OTPs, Error Logs, Users, Groups, Profiles,
Delivery Zones, Feedback, Contact Messages). The custom admin hides any model a
user has no permission for, so those stay invisible automatically.
"""
from __future__ import annotations

SHOP_STAFF_GROUP = "Shop Staff"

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


def sync_shop_staff_group():
    """Create/refresh the Shop Staff group to exactly the SAFE preset.

    Idempotent: `set()` replaces the whole list, so re-running always converges
    to the safe preset and drops anything added by hand. Unknown permissions
    (a model/action that doesn't exist yet) are skipped, never raising — so it
    is safe to call from post_migrate on any DB state.

    Returns (group, granted_count, skipped_codenames).
    """
    from django.contrib.auth.models import Group, Permission

    group, _ = Group.objects.get_or_create(name=SHOP_STAFF_GROUP)

    wanted, skipped = [], []
    for model, actions in SAFE:
        for action in actions:
            codename = f"{action}_{model}"
            perm = Permission.objects.filter(
                content_type__app_label="core", codename=codename).first()
            if perm:
                wanted.append(perm)
            else:
                skipped.append(codename)

    group.permissions.set(wanted)
    return group, len(wanted), skipped
