"""Uploaded files in the database instead of on the disk: for a server whose disk is emptied at every restart."""
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class DatabaseStorage(Storage):
    """Files are asked for through the API, which checks whose they are; so there is no url()."""

    @property
    def _files(self):
        from .models import StoredFile  # late: Django makes the storages before the models
        return StoredFile.objects

    def _open(self, name, mode="rb"):
        content = self._files.filter(name=name).values_list("content", flat=True).first()
        if content is None:
            raise FileNotFoundError(name)
        return ContentFile(bytes(content), name=name)

    def _save(self, name, content):
        raw = b"".join(content.chunks())
        self._files.create(name=name, content=raw, size=len(raw))
        return name

    def delete(self, name):
        self._files.filter(name=name).delete()

    def exists(self, name):
        return self._files.filter(name=name).exists()

    def size(self, name):
        return self._files.values_list("size", flat=True).get(name=name)
