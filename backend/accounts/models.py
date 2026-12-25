from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    """Custom user model with a required, unique email address.

    Email is the login identifier (see ACCOUNT_LOGIN_METHODS in settings), but
    ``username`` is kept as the technical USERNAME_FIELD so that
    ``createsuperuser`` and the Django admin keep working. allauth
    auto-populates ``username`` from the email/social login, so users never
    interact with it directly.
    """

    email = models.EmailField("email address", unique=True)

    class Theme(models.TextChoices):
        SYSTEM = "system", "System"
        LIGHT = "light", "Light"
        DARK = "dark", "Dark"

    # The site theme the user picked, so it follows them between devices. Null
    # means they never picked one while signed in: the frontend then saves the
    # device's current choice here rather than overriding it with a default.
    theme = models.CharField(max_length=8, choices=Theme.choices, null=True, blank=True)

    class Meta(AbstractUser.Meta):
        # Granted to individual users or to a group in the Django admin;
        # superusers hold both implicitly. beta_tester is the beta allowlist
        # (accounts.features); large_requests lifts the request size limit
        # (accounts.limits).
        permissions = [
            ("beta_tester", "Can use features in beta"),
            ("large_requests", "Can submit requests of any size"),
        ]

    def __str__(self):
        return self.email or self.username


class ApiKey(models.Model):
    """A key a script uses the public API with, as the account that made it.

    Made and looked up in ``accounts.api_keys``. The key itself isn't stored.
    Revoking one deletes its row.
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="api_keys")
    name = models.CharField(max_length=100)
    start = models.CharField(max_length=16, help_text="The key's first characters, to recognize it by.")
    key_hash = models.CharField(max_length=64, unique=True)
    can_submit = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "api_keys"
        verbose_name = "API key"
        ordering = ["-created_at", "-id"]

    @property
    def expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= timezone.now()

    def __str__(self):
        return f"{self.name} ({self.start}…)"


class DeletedAccount(models.Model):
    """A deleted account, recorded without anything that identifies it.

    Its id numbers the placeholder that replaces the account's email on its
    requests (``DELETEDUSER<id>@domain``, see ``accounts.deletion``), so the
    number is unique to one person and never reused.
    """

    deleted_at = models.DateTimeField(auto_now_add=True)
    requests_anonymized = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "deleted_accounts"

    def __str__(self):
        return f"Deleted account {self.pk} ({self.deleted_at:%Y-%m-%d})"
