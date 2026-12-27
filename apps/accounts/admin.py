from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Department, Organization, User


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'created_at')
    prepopulated_fields = {'slug': ('name',)}
    search_fields = ('name', 'slug')


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ('name', 'organization')
    list_filter = ('organization',)
    search_fields = ('name', 'organization__name')


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'email', 'organization', 'role', 'is_demo', 'is_staff')
    list_filter = ('organization', 'role', 'is_demo', 'is_staff')
    fieldsets = UserAdmin.fieldsets + (
        ('Tenant & Permissions', {'fields': ('organization', 'departments', 'role', 'is_demo')}),
    )
    filter_horizontal = ('departments', 'groups', 'user_permissions')
