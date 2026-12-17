"""Postman importers (docs/DATA_MODEL.md section 8).

``IMPORTERS`` is the list the default registry is built from. A new format is connected by
adding its importer to this tuple; the registry itself stays untouched.
"""

from ..registry import Importer
from .collection import COLLECTION_IMPORTER_ID, MAX_FOLDER_DEPTH, PostmanCollectionImporter
from .environment import (
    ENVIRONMENT_IMPORTER_ID,
    GLOBALS_IMPORTER_ID,
    PostmanEnvironmentImporter,
    PostmanGlobalsImporter,
)

__all__ = [
    "COLLECTION_IMPORTER_ID",
    "ENVIRONMENT_IMPORTER_ID",
    "GLOBALS_IMPORTER_ID",
    "IMPORTERS",
    "MAX_FOLDER_DEPTH",
    "PostmanCollectionImporter",
    "PostmanEnvironmentImporter",
    "PostmanGlobalsImporter",
]

IMPORTERS: tuple[Importer, ...] = (
    PostmanCollectionImporter(),
    PostmanEnvironmentImporter(),
    PostmanGlobalsImporter(),
)
