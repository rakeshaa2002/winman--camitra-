from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import AuditLog, Client, Firm, User


@admin.register(User)
class CamitraUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("CA Mitra", {"fields": ("firm", "role")}),)
    list_display = ("username", "firm", "role", "is_staff")


admin.site.register(Firm)
admin.site.register(Client)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "model", "record_id", "field", "old_value", "new_value", "user", "action")
    list_filter = ("model", "action")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
