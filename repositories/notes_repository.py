
from uuid import UUID

from sqlalchemy import func, select, or_
from sqlalchemy.orm import Session

from database.models import Note
from database.tenant_session import require_user_id


class NotesRepository:
    """
    PostgreSQL data-access layer for user-owned notes.

    Every operation explicitly filters by user_id.
    PostgreSQL RLS provides an additional ownership boundary.
    """

    @staticmethod
    def create(
        session: Session,
        title: str,
        content: str,
        user_id: UUID | None = None,
    ) -> Note:
        user_id = require_user_id(user_id)
        note = Note(
            user_id=user_id,
            title=title,
            content=content,
        )

        session.add(note)
        session.flush()
        session.refresh(note)

        return note

    @staticmethod
    def get_by_id(
        session: Session,
        note_id: UUID,
        user_id: UUID | None = None,
    ) -> Note | None:
        user_id = require_user_id(user_id)
        statement = select(Note).where(
            Note.id == note_id,
            Note.user_id == user_id,
        )

        return session.scalar(statement)

    @staticmethod
    def update(
        session: Session,
        note: Note,
        title: str | None = None,
        content: str | None = None,
        user_id: UUID | None = None,
    ) -> Note:
        user_id = require_user_id(user_id)
        if note.user_id != user_id:
            raise PermissionError("Cannot modify another user's note.")

        if title is not None:
            note.title = title

        if content is not None:
            note.content = content

        note.updated_at = func.now()

        session.flush()
        session.refresh(note)

        return note

    @staticmethod
    def delete(
        session: Session,
        note: Note,
        user_id: UUID | None = None,
    ) -> None:
        user_id = require_user_id(user_id)
        if note.user_id != user_id:
            raise PermissionError("Cannot delete another user's note.")

        session.delete(note)
        session.flush()

    @staticmethod
    def list_notes(
        session: Session,
        limit: int = 20,
        offset: int = 0,
        user_id: UUID | None = None,
    ) -> tuple[list[Note], int]:
        """
        Return only the authenticated user's notes.
        The total count is also scoped to that user.
        """
        user_id = require_user_id(user_id)
        ownership_filter = Note.user_id == user_id

        count_statement = (
            select(func.count())
            .select_from(Note)
            .where(ownership_filter)
        )

        total = session.scalar(count_statement) or 0

        statement = (
            select(Note)
            .where(ownership_filter)
            .order_by(
                Note.updated_at.desc(),
                Note.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        notes = list(session.scalars(statement).all())

        return notes, total

    @staticmethod
    def search_notes(
        session: Session,
        query: str,
        limit: int = 20,
        offset: int = 0,
        user_id: UUID | None = None,
    ) -> tuple[list[Note], int]:
        """
        Search only the authenticated user's notes.
        """
        user_id = require_user_id(user_id)
        escaped_query = (
            query
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )

        pattern = f"%{escaped_query}%"

        search_filter = or_(
            Note.title.ilike(pattern, escape="\\"),
            Note.content.ilike(pattern, escape="\\"),
        )

        ownership_filter = Note.user_id == user_id

        count_statement = (
            select(func.count())
            .select_from(Note)
            .where(
                ownership_filter,
                search_filter,
            )
        )

        total = session.scalar(count_statement) or 0

        statement = (
            select(Note)
            .where(
                ownership_filter,
                search_filter,
            )
            .order_by(
                Note.updated_at.desc(),
                Note.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        notes = list(session.scalars(statement).all())

        return notes, total
