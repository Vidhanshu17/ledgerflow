from rest_framework.permissions import BasePermission

from .authentication import TenantPrincipal


class IsActiveTenant(BasePermission):
    message = "Valid active tenant API key required."

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        return isinstance(user, TenantPrincipal) and user.organization.is_active
