"""Loading, saving, migrating and patching of the application settings (``settings.json``)."""

from .migrations import CURRENT_SCHEMA_VERSION, migrate_settings
from .patch import apply_patch, changed_sections, section_names
from .store import SETTINGS_FILE_NAME, LoadResult, SettingsStore

__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "SETTINGS_FILE_NAME",
    "LoadResult",
    "SettingsStore",
    "apply_patch",
    "changed_sections",
    "migrate_settings",
    "section_names",
]
