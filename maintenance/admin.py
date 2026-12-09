from django.apps import apps
from django.contrib import admin
from django.db import models
from .forms import PrivateImageInput, PrivatePhotoField
from .media import discard_replaced_file, media_transaction
from .models import Asset, AssetPhoto, WorkOrder, MaintenanceReport, ActionCard, Attachment, TicketEvent, SourceArchive, SourceRecord, LoginRecord, UserProfile


class PreserveDataAdmin(admin.ModelAdmin):
    """Historical records are never physically deleted through the admin."""
    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Asset)
class AssetAdmin(PreserveDataAdmin):
    list_display = ['asset_uid', 'nama_mesin', 'kode_asset', 'serial_number', 'status', 'kondisi']
    search_fields = ['asset_uid', 'nama_mesin', 'kode_asset', 'serial_number']
    list_filter = ['status', 'kondisi', 'is_demo']
    readonly_fields = ['asset_uid']
    formfield_overrides = {models.ImageField: {'form_class': PrivatePhotoField, 'widget': PrivateImageInput}}

    def changeform_view(self, request, *args, **kwargs):
        if request.method == 'POST':
            with media_transaction():
                return super().changeform_view(request, *args, **kwargs)
        return super().changeform_view(request, *args, **kwargs)

    def save_model(self, request, obj, form, change):
        old = Asset.objects.select_for_update().get(pk=obj.pk).gambar if change else None
        if change and 'gambar' not in form.changed_data:
            obj.gambar = old
        super().save_model(request, obj, form, change)
        discard_replaced_file(old, obj.gambar)


class ReadOnlyAdmin(PreserveDataAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(LoginRecord)
class LoginRecordAdmin(ReadOnlyAdmin):
    list_display = ['username', 'successful', 'logged_in_at', 'logged_out_at', 'ip_address']
    list_filter = ['successful', 'logged_in_at']
    search_fields = ['username', 'ip_address']

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser


for model in apps.get_app_config('maintenance').get_models():
    if model in [Asset, LoginRecord, UserProfile]:
        continue
    if model in [AssetPhoto, WorkOrder, MaintenanceReport, ActionCard, Attachment, TicketEvent, SourceArchive, SourceRecord]:
        admin.site.register(model, ReadOnlyAdmin)
    else:
        admin.site.register(model, PreserveDataAdmin)

admin.site.site_header = 'VOMANTIS · Administrasi'
admin.site.site_title = 'VOMANTIS'
admin.site.index_title = 'Data maintenance'
