from django.apps import AppConfig
from django.db.models.signals import post_migrate


def sync_staff_core_permissions(sender, **kwargs):
    """
    Keep the "Shop Staff" group's safe permission preset in sync on every
    migrate, so a newly-added safe model self-heals into staff sidebars.

    The old version of this hook granted EVERY core permission directly to
    EVERY non-superuser staff account on each migrate. That silently re-elevated
    hand-limited accounts (notably `admin`) back to full access on every deploy,
    and because it wrote to user_permissions directly it never showed in the
    admin action log. We now maintain a curated GROUP instead — see core/roles.py.

    Staff get access by being in the Shop Staff group; individual accounts are
    never force-granted anything, so trimming an account by hand finally sticks.
    """
    from .roles import sync_shop_staff_group
    sync_shop_staff_group()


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
