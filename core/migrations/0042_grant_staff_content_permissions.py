"""
Give existing staff accounts the permissions they need to manage site content.

The back-office account was missing change/add permissions for several models
(Footer Links, Hero Photos, Hero Videos, How-It-Works Steps, Site Settings,
About Page), so those admin pages returned 403 Forbidden or rendered with no
save button. That was previously papered over by hardcoding
`has_change_permission -> True` on a couple of ModelAdmins, which bypassed
Django's permission system entirely for every staff user.

This grants the real permissions instead, so authorization lives in the
permission system where it belongs.

Only affects staff accounts that already exist when this runs; new accounts
are unaffected and can be given narrower access as usual.
"""
from django.db import migrations


def grant_core_permissions(apps, schema_editor):
    User = apps.get_model("auth", "User")
    Permission = apps.get_model("auth", "Permission")

    # Permissions are created by post_migrate, so on a brand-new database this
    # set can be empty — harmless, because a new database has no staff users.
    core_perms = list(Permission.objects.filter(content_type__app_label="core"))
    if not core_perms:
        return

    for user in User.objects.filter(is_staff=True, is_superuser=False):
        user.user_permissions.add(*core_perms)


def noop_reverse(apps, schema_editor):
    # Deliberately not revoking: stripping permissions on reverse could lock
    # the site owner out of their own admin.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0041_branch_show_phone_alter_branch_phone"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(grant_core_permissions, noop_reverse),
    ]
