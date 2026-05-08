"""
app/storage.py — Abstract storage layer for file uploads.

Provides a StorageBackend ABC and concrete implementations:
  - LocalStorage: writes to UPLOAD_FOLDER on the local filesystem
  - S3Storage: stub for future AWS S3 deployment

Use get_storage() to obtain the configured backend instance.
"""

import os
from abc import ABC, abstractmethod
from flask import current_app


class StorageBackend(ABC):
    """Abstract base class defining the file storage interface."""

    @abstractmethod
    def save(self, filename: str, file_obj) -> str:
        """Save file_obj to storage under filename. Returns the storage path/key."""
        raise NotImplementedError

    @abstractmethod
    def get_path(self, filename: str) -> str:
        """Return the local filesystem path for reading (for openpyxl compatibility)."""
        raise NotImplementedError

    @abstractmethod
    def delete(self, filename: str) -> None:
        """Delete the file identified by filename."""
        raise NotImplementedError


class LocalStorage(StorageBackend):
    """Stores files on the local filesystem under UPLOAD_FOLDER."""

    def __init__(self, upload_folder: str):
        self.upload_folder = upload_folder

    def save(self, filename: str, file_obj) -> str:
        """Save file_obj to UPLOAD_FOLDER/filename. Returns the full path."""
        path = os.path.join(self.upload_folder, filename)
        file_obj.save(path)
        return path

    def get_path(self, filename: str) -> str:
        """Return the full filesystem path for the given filename."""
        return os.path.join(self.upload_folder, filename)

    def delete(self, filename: str) -> None:
        """Remove the file from UPLOAD_FOLDER. Silently ignores missing files."""
        path = os.path.join(self.upload_folder, filename)
        try:
            os.remove(path)
        except OSError:
            pass


class S3Storage(StorageBackend):
    """Stub implementation for AWS S3. Not yet implemented."""

    def save(self, filename: str, file_obj) -> str:
        raise NotImplementedError("S3Storage.save() is not yet implemented.")

    def get_path(self, filename: str) -> str:
        raise NotImplementedError("S3Storage.get_path() is not yet implemented.")

    def delete(self, filename: str) -> None:
        raise NotImplementedError("S3Storage.delete() is not yet implemented.")


def get_storage() -> StorageBackend:
    """
    Factory function that returns the configured StorageBackend instance.

    Reads current_app.config.get('STORAGE_BACKEND', 'local'):
      - 'local' → LocalStorage(UPLOAD_FOLDER)
      - 's3'    → S3Storage()
    """
    backend = current_app.config.get('STORAGE_BACKEND', 'local')
    if backend == 's3':
        return S3Storage()
    # Default to local storage
    upload_folder = current_app.config['UPLOAD_FOLDER']
    return LocalStorage(upload_folder)
