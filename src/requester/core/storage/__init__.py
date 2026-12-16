"""Workspace storage: folder layout, repositories, atomic writes and migrations.

See docs/DATA_MODEL.md sections 3 and 9 and docs/ARCHITECTURE.md section 7.
"""

from .atomic import FileStamp, atomic_write_bytes, backup_path
from .local_state import LocalStateRepo, PersistResult
from .local_state_model import LOCAL_STATE_FILE, LocalState
from .local_state_secrets import SecretStore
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
    "LOCAL_STATE_FILE",
    "MIGRATIONS",
    "WORKSPACE_FILE",
    "CollectionRepo",
    "EntryInfo",
    "EnvironmentRepo",
    "ExternalChanges",
    "FileStamp",
    "GlobalsRepo",
    "LoadProblem",
    "LocalState",
    "LocalStateRepo",
    "MigrationRegistry",
    "MigrationStep",
    "PersistResult",
    "SecretStore",
    "Workspace",
    "WorkspaceChanges",
    "WorkspaceInfo",
    "atomic_write_bytes",
    "backup_path",
    "slugify",
]
