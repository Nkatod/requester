"""Postman importers (docs/DATA_MODEL.md section 8).

``IMPORTERS`` is the list the default registry is built from. The collection importer
(T-021b) is connected by adding it to this tuple; the registry itself stays untouched.
"""

from ..registry import Importer
from .environment import (
    ENVIRONMENT_IMPORTER_ID,
    GLOBALS_IMPORTER_ID,
    PostmanEnvironmentImporter,
    PostmanGlobalsImporter,
)

__all__ = [
    "ENVIRONMENT_IMPORTER_ID",
    "GLOBALS_IMPORTER_ID",
    "IMPORTERS",
    "PostmanEnvironmentImporter",
    "PostmanGlobalsImporter",
]

IMPORTERS: tuple[Importer, ...] = (
    PostmanEnvironmentImporter(),
    PostmanGlobalsImporter(),
)
