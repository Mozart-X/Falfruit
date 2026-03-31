from django.apps import AppConfig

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
