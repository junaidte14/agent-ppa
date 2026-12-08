
from contextlib import contextmanager
from typing import Callable, Iterator
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from database.connection import SessionLocal
from database.tenant_session import require_user_id
from repositories.notes_repository import NotesRepository


class NotesService:
    """
    Application service for user-owned note management.

    Every operation requires an authenticated user ID.

    The service establishes PostgreSQL transaction-local
    tenant context before executing repository operations.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
    ):
        self.session_factory = session_factory

    @contextmanager
    def _user_session(
        self,
        user_id: UUID,
    ) -> Iterator[Session]:
        """
        Open a transaction scoped to one authenticated user.

        This explicitly establishes the PostgreSQL setting
        consumed by the notes Row-Level Security policy.
        """

        user_id = require_user_id(user_id)
        with self.session_factory() as session:
            with session.begin():

                session.execute(
                    text(
                        "SELECT set_config("
                        "'app.current_user_id', "
                        ":user_id, true)"
                    ),
                    {"user_id": str(user_id)},
                )

                yield session

    @staticmethod
    def _validate_title(title: str) -> str:
        if not isinstance(title, str):
            raise ValueError("title must be a string.")

        title = title.strip()

        if not title:
            raise ValueError("title must not be empty.")

        if len(title) > 255:
            raise ValueError("title must not exceed 255 characters.")

        return title

    @staticmethod
    def _validate_content(content: str) -> str:
        if not isinstance(content, str):
            raise ValueError("content must be a string.")

        if not content.strip():
            raise ValueError("content must not be empty.")

        return content

    @staticmethod
    def _serialize(note) -> dict:
        return {
            "id": str(note.id),
            "title": note.title,
            "content": note.content,
            "created_at": note.created_at.isoformat(),
            "updated_at": note.updated_at.isoformat(),
        }

    @staticmethod
    def _validate_pagination(
        limit: int,
        offset: int,
    ) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be an integer.")

        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("offset must be an integer.")

        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")

        if offset < 0:
            raise ValueError("offset must be zero or greater.")

    @staticmethod
    def _validate_search_query(query: str) -> str:
        if not isinstance(query, str):
            raise ValueError("query must be a string.")

        query = query.strip()

        if not query:
            raise ValueError("query must not be empty.")

        if len(query) > 200:
            raise ValueError("query must not exceed 200 characters.")

        return query

    def create_note(
        self,
        title: str,
        content: str,
        user_id: UUID | None = None,
    ) -> dict:

        title = self._validate_title(title)
        content = self._validate_content(content)

        with self._user_session(user_id) as session:
            note = NotesRepository.create(
                session=session,
                user_id=user_id,
                title=title,
                content=content,
            )

            result = self._serialize(note)

        return result

    def get_note(
        self,
        note_id: UUID,
        user_id: UUID | None = None,
    ) -> dict | None:

        with self._user_session(user_id) as session:
            note = NotesRepository.get_by_id(
                session=session,
                user_id=user_id,
                note_id=note_id,
            )

            if note is None:
                return None

            return self._serialize(note)

    def update_note(
        self,
        note_id: UUID,
        title: str | None = None,
        content: str | None = None,
        user_id: UUID | None = None,
    ) -> dict | None:

        if title is None and content is None:
            raise ValueError(
                "At least one of title or content must be supplied."
            )

        if title is not None:
            title = self._validate_title(title)

        if content is not None:
            content = self._validate_content(content)

        with self._user_session(user_id) as session:

            note = NotesRepository.get_by_id(
                session=session,
                user_id=user_id,
                note_id=note_id,
            )

            if note is None:
                return None

            note = NotesRepository.update(
                session=session,
                note=note,
                user_id=user_id,
                title=title,
                content=content,
            )

            result = self._serialize(note)

        return result

    def delete_note(
        self,
        note_id: UUID,
        user_id: UUID | None = None,
    ) -> bool:

        with self._user_session(user_id) as session:

            note = NotesRepository.get_by_id(
                session=session,
                user_id=user_id,
                note_id=note_id,
            )

            if note is None:
                return False

            NotesRepository.delete(
                session=session,
                note=note,
                user_id=user_id,
            )

        return True

    def list_notes(
        self,
        limit: int = 20,
        offset: int = 0,
        user_id: UUID | None = None,
    ) -> dict:

        self._validate_pagination(limit, offset)

        with self._user_session(user_id) as session:

            notes, total = NotesRepository.list_notes(
                session=session,
                user_id=user_id,
                limit=limit,
                offset=offset,
            )

            result = {
                "notes": [
                    self._serialize(note)
                    for note in notes
                ],
                "total": total,
                "limit": limit,
                "offset": offset,
            }

        return result

    def search_notes(
        self,
        query: str,
        limit: int = 20,
        offset: int = 0,
        user_id: UUID | None = None,
    ) -> dict:

        query = self._validate_search_query(query)
        self._validate_pagination(limit, offset)

        with self._user_session(user_id) as session:

            notes, total = NotesRepository.search_notes(
                session=session,
                user_id=user_id,
                query=query,
                limit=limit,
                offset=offset,
            )

            result = {
                "query": query,
                "notes": [
                    self._serialize(note)
                    for note in notes
                ],
                "total": total,
                "limit": limit,
                "offset": offset,
            }

        return result


notes_service = NotesService()
