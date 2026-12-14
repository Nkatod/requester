"""Scripts (docs/DATA_MODEL.md section 2.5)."""

from typing import Literal

from .base import RequesterModel

__all__ = ["Script", "ScriptEvent", "ScriptLanguage"]

type ScriptEvent = Literal["prerequest", "postresponse"]
type ScriptLanguage = Literal["python", "javascript"]


class Script(RequesterModel):
    """A pre-request or post-response script.

    ``javascript`` scripts exist only as imported from Postman; they are disabled
    (``enabled=False``) and never executed.
    """

    event: ScriptEvent
    language: ScriptLanguage
    code: str = ""
    enabled: bool = True
