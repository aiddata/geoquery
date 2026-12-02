from django.contrib.auth.models import AbstractUser
from django.db import models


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
        # The beta allowlist: grant to individual users or to a group in the
        # Django admin. Superusers hold it implicitly. See accounts.features.
        permissions = [("beta_tester", "Can use features in beta")]

    def __str__(self):
        return self.email or self.username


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
