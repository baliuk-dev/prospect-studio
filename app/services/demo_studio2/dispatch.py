"""The renderer choice. The ONLY module of Demo Studio 2.0 that the old Demo Studio imports.

An old (v1) demo has schema_version 1 (or none: specs saved before the field existed) and is
always rendered by the old renderer, unchanged. Only format 2 goes to the template library.
"""


def is_v2(data) -> bool:
    """True only for a site_spec of format 2 (a dict, or a parsed LibrarySpec)."""
    if isinstance(data, dict):
        return data.get("schema_version") == 2
    return getattr(data, "schema_version", None) == 2 and hasattr(data, "library")
