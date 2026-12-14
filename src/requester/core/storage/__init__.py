"""Workspace storage: folder layout, repositories, atomic writes and migrations.

See docs/DATA_MODEL.md sections 3 and 9 and docs/ARCHITECTURE.md section 7.
"""

from .atomic import FileStamp, atomic_write_bytes, backup_path
from .meta import WORKSPACE_FILE, WorkspaceInfo
from .migrations import MIGRATIONS, MigrationRegistry, MigrationStep
from .naming import slugify
from .repos import (
    CollectionRepo,
    EntryInfo,
    EnvironmentRepo,
    ExternalChanges,
    GlobalsRepo,
    LoadProblem,
)
from .workspace import LOCAL_DIR, Workspace, WorkspaceChanges

__all__ = [
    "LOCAL_DIR",
    "MIGRATIONS",
    "WORKSPACE_FILE",
    "CollectionRepo",
    "EntryInfo",
    "EnvironmentRepo",
    "ExternalChanges",
    "FileStamp",
    "GlobalsRepo",
    "LoadProblem",
    "MigrationRegistry",
    "MigrationStep",
    "Workspace",
    "WorkspaceChanges",
    "WorkspaceInfo",
    "atomic_write_bytes",
    "backup_path",
    "slugify",
]
