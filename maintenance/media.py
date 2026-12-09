import os
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from io import BytesIO
from pathlib import Path, PurePosixPath
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.db import transaction
from django.http import FileResponse, Http404
from PIL import Image, ImageOps


WEBP_MAX_BYTES = 500_000
_upload_undo = ContextVar('upload_undo', default=None)


@contextmanager
def media_transaction():
    """Remove newly written files if the corresponding database writes roll back."""
    parent = _upload_undo.get()
    with ExitStack() as undo:
        token = _upload_undo.set(undo)
        try:
            with transaction.atomic():
                yield
        finally:
            _upload_undo.reset(token)
        committed_files = undo.pop_all()
        if parent is not None:
            parent.callback(committed_files.close)


def encode_webp(file):
    try:
        file.seek(0)
        with Image.open(file) as source:
            source.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            frame = ImageOps.exif_transpose(source)
            image = frame.convert('RGBA' if frame.has_transparency_data else 'RGB')
        image.info.clear()
        while True:
            for quality in (82, 65):
                output = BytesIO()
                image.save(output, format='WEBP', quality=quality)
                if output.tell() <= WEBP_MAX_BYTES:
                    return output.getvalue()
            image.thumbnail((max(1, image.width * 3 // 4), max(1, image.height * 3 // 4)), Image.Resampling.LANCZOS)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValidationError('Foto tidak valid atau terlalu besar untuk diproses.') from exc
    finally:
        file.seek(0)


class PrivateMediaStorage(FileSystemStorage):
    """Keep the original upload and a private, replaceable WebP alongside it."""

    @staticmethod
    def preview_name(name):
        return f'previews/{name}.webp'

    def _publish_preview(self, name, data):
        preview = self.preview_name(name)
        temporary = str(PurePosixPath(preview).with_name(f'{uuid4().hex}.tmp'))
        try:
            temporary = super()._save(temporary, ContentFile(data))
            os.replace(self.path(temporary), self.path(preview))
        finally:
            super().delete(temporary)

    def _save(self, name, content):
        preview = getattr(content, 'webp_preview', None)
        if preview is None and Path(name).suffix.lower() in Image.registered_extensions():
            preview = encode_webp(content)
        saved = super()._save(name, content)
        try:
            if preview is not None:
                self._publish_preview(saved, preview)
        except Exception:
            super().delete(saved)
            raise
        undo = _upload_undo.get()
        if undo is not None:
            undo.callback(self.delete, saved)
        return saved

    def open_preview(self, name):
        preview = self.preview_name(name)
        try:
            return self.open(preview, 'rb')
        except FileNotFoundError:
            # Existing installations can have originals uploaded before WebP support.
            with self.open(name, 'rb') as original:
                data = encode_webp(original)
            try:
                self._publish_preview(name, data)
            except PermissionError:
                # Windows can hold a preview open when another request created it first.
                if not self.exists(preview):
                    raise
            return self.open(preview, 'rb')

    def delete(self, name):
        super().delete(self.preview_name(name))
        super().delete(name)


def discard_replaced_file(old, new=None):
    if not old or (new and new.name == old.name):
        return

    def delete_if_unused():
        if not old.field.model.objects.filter(**{old.field.name: old.name}).exists():
            old.storage.delete(old.name)
    transaction.on_commit(delete_if_unused, robust=True)


def media_response(request, field, *, filename=None, video_type=None):
    if not field:
        raise Http404
    filename = filename or Path(field.name).name
    download = request.GET.get('original') == '1'
    try:
        if video_type or download:
            response = FileResponse(field.open('rb'), as_attachment=download, filename=filename, content_type=video_type)
        else:
            stream = field.storage.open_preview(field.name)
            response = FileResponse(stream, content_type='image/webp', filename=f'{Path(filename).stem}.webp')
    except (FileNotFoundError, ValidationError) as exc:
        raise Http404 from exc
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
