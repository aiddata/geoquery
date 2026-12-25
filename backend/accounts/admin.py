from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import ApiKey, DeletedAccount, User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ("username", "email", "is_staff", "is_active", "date_joined")
    list_filter = ("is_staff", "is_superuser", "is_active")
    search_fields = ("username", "email", "first_name", "last_name")
    ordering = ("email",)


@admin.register(ApiKey)
class ApiKeyAdmin(admin.ModelAdmin):
    """For seeing who has keys and revoking them. Users make their own."""

    list_display = ("name", "start", "user", "can_submit", "created_at", "last_used_at", "expires_at")
    list_select_related = ("user",)
    search_fields = ("name", "start", "user__email")
    exclude = ("key_hash",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(DeletedAccount)
class DeletedAccountAdmin(admin.ModelAdmin):
    """Deleted accounts, for counting; nothing here identifies anyone."""

    list_display = ("id", "deleted_at", "requests_anonymized")
    ordering = ("-deleted_at",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
