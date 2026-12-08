
import json
from typing import Any
from uuid import UUID

from database.tenant import get_current_user_id

from tools.base import Tool
from tools.schemas import (
    CreateNoteInput,
    DeleteNoteInput,
    GetNoteInput,
    UpdateNoteInput,
    ListNotesInput,
    SearchNotesInput,
)

from services.notes_service import notes_service


def _current_user_id() -> UUID:
    """
    Resolve the authenticated user from the request context.

    Agent note tools must never operate without an identity.
    """

    user_id = get_current_user_id()

    if user_id is None:
        raise PermissionError(
            "Authenticated user context is required for note operations."
        )

    return user_id


def _json_result(data: dict[str, Any]) -> str:
    return json.dumps(
        data,
        ensure_ascii=False,
    )


def create_note(
    title: str,
    content: str,
) -> str:

    note = notes_service.create_note(
        user_id=_current_user_id(),
        title=title,
        content=content,
    )

    return _json_result({
        "status": "created",
        "note": note,
    })


def get_note(
    note_id: UUID,
) -> str:

    note = notes_service.get_note(
        user_id=_current_user_id(),
        note_id=note_id,
    )

    if note is None:
        return _json_result({
            "status": "not_found",
            "message": "The requested note does not exist.",
        })

    return _json_result({
        "status": "found",
        "note": note,
    })


def update_note(
    note_id: UUID,
    title: str | None = None,
    content: str | None = None,
) -> str:

    note = notes_service.update_note(
        user_id=_current_user_id(),
        note_id=note_id,
        title=title,
        content=content,
    )

    if note is None:
        return _json_result({
            "status": "not_found",
            "message": "The requested note does not exist.",
        })

    return _json_result({
        "status": "updated",
        "note": note,
    })


def delete_note(
    note_id: UUID,
) -> str:

    deleted = notes_service.delete_note(
        user_id=_current_user_id(),
        note_id=note_id,
    )

    if not deleted:
        return _json_result({
            "status": "not_found",
            "message": "The requested note does not exist.",
        })

    return _json_result({
        "status": "deleted",
        "note_id": str(note_id),
    })


def list_notes(
    limit: int = 20,
    offset: int = 0,
) -> str:

    result = notes_service.list_notes(
        user_id=_current_user_id(),
        limit=limit,
        offset=offset,
    )

    return _json_result({
        "status": "found",
        **result,
    })


def search_notes(
    query: str,
    limit: int = 20,
    offset: int = 0,
) -> str:

    result = notes_service.search_notes(
        user_id=_current_user_id(),
        query=query,
        limit=limit,
        offset=offset,
    )

    return _json_result({
        "status": "found",
        **result,
    })


def check_note_exists(
    arguments: dict[str, Any],
) -> str | None:
    """
    Prevent approval requests for notes that do not exist.

    The same ownership check is performed again immediately
    before executing an approved deletion.
    """

    note_id = arguments["note_id"]

    note = notes_service.get_note(
        user_id=_current_user_id(),
        note_id=note_id,
    )

    if note is None:
        return _json_result({
            "status": "not_found",
            "message": "The requested note does not exist.",
        })

    return None

NOTE_TOOLS = [
    Tool(
        name="create_note",
        description=(
            "Create a personal note with a title and content. "
            "Use this when the user asks to save or remember "
            "information as a note."
        ),
        args_schema=CreateNoteInput,
        function=create_note,
        required_permission="notes:create",
    ),
    Tool(
        name="get_note",
        description=(
            "Retrieve a previously created note using its UUID."
        ),
        args_schema=GetNoteInput,
        function=get_note,
        required_permission="notes:read",
    ),
    Tool(
        name="update_note",
        description=(
            "Update the title or content of an existing note. "
            "The note UUID is required."
        ),
        args_schema=UpdateNoteInput,
        function=update_note,
        required_permission="notes:update",
    ),
    Tool(
        name="delete_note",
        description="Permanently delete an existing note.",
        args_schema=DeleteNoteInput,
        function=delete_note,
        required_permission="notes:delete",
        requires_approval=True,
        pre_execution_check=check_note_exists,
    ),
    Tool(
        name="list_notes",
        description=(
            "List the authenticated user's saved notes, "
            "ordered by most recently updated. "
            "Supports pagination using limit and offset."
        ),
        args_schema=ListNotesInput,
        function=list_notes,
        required_permission="notes:read",
    ),
    Tool(
        name="search_notes",
        description=(
            "Search the authenticated user's notes by matching "
            "text in their titles or content. "
            "Supports pagination using limit and offset."
        ),
        args_schema=SearchNotesInput,
        function=search_notes,
        required_permission="notes:read",
    ),
]
