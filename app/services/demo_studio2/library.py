"""The template library of the running app.

The store is TEMPLATE_LIBRARY_DIR when set (tests, the stage 3 technical fixture), otherwise
the built-in store of app/services/template_library/store. The registry validates every
package once and is cached; reset() rescans (tests, after adding a release).
"""
import os
from functools import lru_cache
from pathlib import Path

from app.services.template_library.constants import STORE_DIR
from app.services.template_library.registry import Registry
from app.services.template_library.serve import ResourceReader


def store_dir() -> Path:
    value = (os.environ.get("TEMPLATE_LIBRARY_DIR") or "").strip()
    return Path(value) if value else STORE_DIR


@lru_cache(maxsize=1)
def _registry(root: str) -> Registry:
    return Registry(Path(root))


def registry() -> Registry:
    return _registry(str(store_dir()))


@lru_cache(maxsize=1)
def _reader(root: str) -> ResourceReader:
    return ResourceReader(_registry(root))


def reader() -> ResourceReader:
    return _reader(str(store_dir()))


def reset() -> None:
    _registry.cache_clear()
    _reader.cache_clear()
