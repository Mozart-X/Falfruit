from django.apps import AppConfig
from django.db.models.signals import post_migrate


def sync_staff_core_permissions(sender, **kwargs):
    """
    Give every existing non-superuser staff account the permissions for any
    core model they don't have yet.

    Migration 0042 granted the core permissions that existed *at that moment*.
    Models added later (ErrorLog in 0044, SmsSettings/Otp in 0045) were never
    granted, so they silently vanished from the admin sidebar for staff users
    while still showing for superusers — which is how SMS Settings became
    unreachable. Running on post_migrate makes this self-healing: add a model,
    migrate, and staff can see it.

    Only ADDS permissions, never revokes, so narrowing a specific account by
    hand still works for non-core apps.
    """
    from django.contrib.auth.models import User, Permission

    core_perms = list(Permission.objects.filter(content_type__app_label="core"))
    if not core_perms:
        return
    for user in User.objects.filter(is_staff=True, is_superuser=False):
        have = set(user.user_permissions.values_list("id", flat=True))
        missing = [p for p in core_perms if p.id not in have]
        if missing:
            user.user_permissions.add(*missing)


def patch_django_context():
    # Patch Django Context copy for Python 3.14
    from django.template.context import Context
    def _patched_copy(self):
        duplicate = Context()
        duplicate.dicts = self.dicts[:]
        duplicate.template = getattr(self, "template", None)
        return duplicate
    Context.__copy__ = _patched_copy

class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Falfruit Content Management"

    def ready(self):
        patch_django_context()
        # Runs after every `migrate`, so a newly added model never ends up
        # invisible to staff the way SMS Settings did.
        post_migrate.connect(sync_staff_core_permissions, sender=self)
