from django.contrib import admin, messages
from unfold.admin import ModelAdmin

from .models import APIKey, Organization
from .services import create_api_key, revoke_api_key


@admin.register(Organization)
class OrganizationAdmin(ModelAdmin):
    list_display = ("name", "slug", "currency", "billing_email", "is_active", "created_at")
    search_fields = ("name", "slug", "billing_email")
    list_filter = ("currency", "is_active")
    prepopulated_fields = {"slug": ("name",)}
    actions = ["generate_new_api_key"]

    @admin.action(description="Generate new API key for selected organization")
    def generate_new_api_key(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(
                request,
                "Select exactly one organization to generate an API key.",
                level=messages.ERROR,
            )
            return
        org = queryset.first()
        _, raw_key = create_api_key(organization=org, name="Admin Generated Key")
        self.message_user(
            request,
            f"Copy this API key now (shown once): {raw_key}",
            level=messages.WARNING,
        )


@admin.register(APIKey)
class APIKeyAdmin(ModelAdmin):
    list_display = ("prefix", "name", "organization", "last_used_at", "revoked_at", "created_at")
    list_filter = ("organization", "revoked_at")
    search_fields = ("prefix", "name", "organization__name")
    readonly_fields = ("prefix", "hashed_key", "last_used_at", "revoked_at", "created_at")
    actions = ["revoke_selected_keys"]

    @admin.action(description="Revoke selected API keys")
    def revoke_selected_keys(self, request, queryset):
        count = 0
        for key in queryset.filter(revoked_at__isnull=True):
            revoke_api_key(api_key=key)
            count += 1
        self.message_user(request, f"Revoked {count} API key(s).", level=messages.SUCCESS)
