"""Storage backend abstraction for CleverCrest AI.

Provides a provider-neutral interface (StorageBackend) with an initial
LocalStorageBackend implementation. Ensures opaque storage keys, path traversal
protection, atomic writes, and compensation cleanup.
"""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
import os
import uuid

from app.core.config import settings


class StorageError(Exception):
    """Base exception for storage errors."""
    pass


class StorageNotFoundError(StorageError):
    """Raised when a requested storage key does not exist."""
    pass


class StorageTraversalError(StorageError):
    """Raised when an operation attempts to escape the root storage directory."""
    pass


class StorageBackend(ABC):
    """Abstract interface for document file storage."""

    @abstractmethod
    def store(self, content: bytes, original_filename: str = "", prefix: str = "") -> str:
        """Store content bytes and return an opaque storage key."""
        pass

    @abstractmethod
    def retrieve(self, storage_key: str) -> bytes:
        """Retrieve content bytes for the given storage key."""
        pass

    @abstractmethod
    def delete(self, storage_key: str) -> bool:
        """Delete file associated with storage_key. Returns True if deleted, False if not found."""
        pass

    @abstractmethod
    def exists(self, storage_key: str) -> bool:
        """Check whether the given storage key exists."""
        pass

    @abstractmethod
    def get_local_path(self, storage_key: str) -> Path:
        """Get the resolved local filesystem Path. Raises if outside storage root or unsupported."""
        pass


class LocalStorageBackend(StorageBackend):
    """Local filesystem implementation of StorageBackend.
    
    Generates opaque keys structured as '{prefix}/{year}/{month}/{uuid4}{ext}'.
    Validates all path resolutions strictly against base_dir to prevent path traversal.
    """

    def __init__(self, base_dir: Path | str | None = None) -> None:
        if base_dir is None:
            base_dir = settings.storage_local_root
        base_path = Path(base_dir)
        if not base_path.is_absolute():
            # Anchor relative paths to backend directory so working directory shifts never break storage resolution
            backend_dir = Path(__file__).resolve().parent.parent.parent
            base_path = (backend_dir / base_path).resolve()
        else:
            base_path = base_path.resolve()
        self.base_dir = base_path
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_safe_path(self, storage_key: str) -> Path:
        """Resolve a storage_key to an absolute Path, preventing path traversal."""
        # Normalize slashes
        clean_key = storage_key.replace("\\", "/").strip().lstrip("/")
        if not clean_key or ".." in clean_key.split("/"):
            raise StorageTraversalError(f"Invalid storage key: {storage_key}")

        target_path = (self.base_dir / clean_key).resolve()

        try:
            target_path.relative_to(self.base_dir)
        except ValueError:
            raise StorageTraversalError(f"Path traversal detected for key: {storage_key}")

        return target_path

    def _generate_opaque_key(self, original_filename: str = "", prefix: str = "") -> str:
        """Generate an opaque, date-partitioned storage key preserving file extension."""
        now = datetime.now(timezone.utc)
        year_month = f"{now.year:04d}/{now.month:02d}"
        random_id = str(uuid.uuid4())

        ext = ""
        if original_filename:
            raw_ext = Path(original_filename).suffix.lower()
            # Only keep safe alphanumeric extensions up to 10 chars
            if raw_ext.startswith(".") and raw_ext[1:].isalnum() and len(raw_ext) <= 10:
                ext = raw_ext

        filename = f"{random_id}{ext}"

        parts = []
        if prefix:
            clean_prefix = prefix.strip().strip("/\\").replace("\\", "/")
            if ".." in clean_prefix.split("/"):
                raise StorageTraversalError(f"Invalid prefix: {prefix}")
            parts.append(clean_prefix)

        parts.append(year_month)
        parts.append(filename)

        return "/".join(parts)

    def store(self, content: bytes, original_filename: str = "", prefix: str = "") -> str:
        key = self._generate_opaque_key(original_filename=original_filename, prefix=prefix)
        file_path = self._resolve_safe_path(key)

        file_path.parent.mkdir(parents=True, exist_ok=True)

        # Write to temporary file in the same directory, then rename atomically
        temp_path = file_path.with_name(f".tmp_{file_path.name}_{uuid.uuid4().hex}")
        try:
            with open(temp_path, "wb") as f:
                f.write(content)
            # Atomic replace
            os.replace(temp_path, file_path)
        except Exception as e:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass
            raise StorageError(f"Failed to store file: {e}") from e

        return key

    def retrieve(self, storage_key: str) -> bytes:
        file_path = self._resolve_safe_path(storage_key)
        if not file_path.is_file():
            raise StorageNotFoundError(f"Storage object not found: {storage_key}")

        try:
            with open(file_path, "rb") as f:
                return f.read()
        except OSError as e:
            raise StorageError(f"Failed to read storage key {storage_key}: {e}") from e

    def delete(self, storage_key: str) -> bool:
        try:
            file_path = self._resolve_safe_path(storage_key)
        except StorageTraversalError:
            return False

        if not file_path.is_file():
            return False

        try:
            file_path.unlink()
            return True
        except OSError as e:
            raise StorageError(f"Failed to delete storage key {storage_key}: {e}") from e

    def exists(self, storage_key: str) -> bool:
        try:
            file_path = self._resolve_safe_path(storage_key)
            return file_path.is_file()
        except (StorageTraversalError, OSError):
            return False

    def get_local_path(self, storage_key: str) -> Path:
        file_path = self._resolve_safe_path(storage_key)
        if not file_path.is_file():
            raise StorageNotFoundError(f"Storage object not found: {storage_key}")
        return file_path


_storage_backend_instance: StorageBackend | None = None


def get_storage_backend() -> StorageBackend:
    """Return the configured StorageBackend singleton."""
    global _storage_backend_instance
    if _storage_backend_instance is None:
        if settings.storage_type.lower() == "local":
            _storage_backend_instance = LocalStorageBackend()
        else:
            raise ValueError(f"Unsupported storage type: {settings.storage_type}")
    return _storage_backend_instance


def reset_storage_backend() -> None:
    """Reset the singleton instance (useful for test isolation)."""
    global _storage_backend_instance
    _storage_backend_instance = None
