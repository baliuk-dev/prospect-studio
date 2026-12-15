"""Errors of the template library. Each carries a machine code and a list of problems."""
from typing import Iterable, Optional


class LibraryError(Exception):
    code = "library_error"

    def __init__(self, message: str, problems: Optional[Iterable[str]] = None) -> None:
        super().__init__(message)
        self.problems = list(problems or [])


class UnsafePathError(LibraryError, ValueError):
    """Also a ValueError: inside manifest validation it becomes an ordinary validation error."""
    code = "unsafe_path"


class ManifestError(LibraryError):
    code = "invalid_manifest"


class IntegrityError(LibraryError):
    """A file or a package differs from its recorded checksum (changed, damaged, swapped)."""
    code = "integrity"


class ResourceError(LibraryError):
    """A file is missing, of a type that is not allowed, or its content is not what its type says."""
    code = "invalid_resource"


class NotFoundError(LibraryError):
    code = "not_found"


class CompatibilityError(LibraryError):
    code = "incompatible"
