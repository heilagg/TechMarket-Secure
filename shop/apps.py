from django.apps import AppConfig


class ShopConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'shop'

    def ready(self):
        # Import registers the security-logging signal receivers
        # (login / logout / failed login).
        from . import security_logging  # noqa: F401
