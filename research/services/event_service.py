
import json
from typing import Any, Callable
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from database.connection import SessionLocal
from research.models import ResearchEvent
from research.repositories.event_repository import (
    ResearchEventRepository,
)
from research.repositories.experiment_repository import (
    ResearchExperimentRepository,
)
from research.repositories.trial_repository import (
    ResearchTrialRepository,
)


class ResearchEventIdempotencyConflictError(ValueError):
    """Raised when an event ID is reused with different event data."""


class ResearchEventService:
    """Application service for append-only research events."""

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
    ):
        self.session_factory = session_factory

    @staticmethod
    def _validate_uuid(
        value: UUID | None,
        field_name: str,
        required: bool = False,
    ) -> None:
        if value is None and required:
            raise ValueError(f"{field_name} is required.")

        if value is not None and not isinstance(value, UUID):
            raise ValueError(f"{field_name} must be a UUID.")

    @staticmethod
    def _validate_string(
        value: str | None,
        field_name: str,
        max_length: int,
        required: bool = False,
    ) -> str | None:
        if value is None:
            if required:
                raise ValueError(f"{field_name} is required.")
            return None

        if not isinstance(value, str):
            raise ValueError(f"{field_name} must be a string.")

        value = value.strip()

        if not value:
            raise ValueError(f"{field_name} must not be empty.")

        if len(value) > max_length:
            raise ValueError(
                f"{field_name} must not exceed {max_length} characters."
            )

        return value

    @staticmethod
    def _validate_event_data(
        event_data: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if event_data is None:
            return {}

        if not isinstance(event_data, dict):
            raise ValueError("event_data must be a dictionary.")

        try:
            return json.loads(json.dumps(event_data))
        except (TypeError, ValueError) as error:
            raise ValueError(
                "event_data contains data that cannot be stored as JSON."
            ) from error

    @staticmethod
    def _validate_duration(duration_ms: int | None) -> None:
        if duration_ms is None:
            return

        if isinstance(duration_ms, bool) or not isinstance(
            duration_ms, int
        ):
            raise ValueError("duration_ms must be an integer or None.")

        if duration_ms < 0:
            raise ValueError("duration_ms must be zero or greater.")

    @staticmethod
    def _serialize(event: ResearchEvent) -> dict[str, Any]:
        return {
            "id": str(event.id),
            "event_id": str(event.event_id),
            "experiment_id": str(event.experiment_id),
            "trial_id": (
                str(event.trial_id)
                if event.trial_id is not None else None
            ),
            "event_type": event.event_type,
            "event_status": event.event_status,
            "tool_name": event.tool_name,
            "event_data": event.event_data,
            "duration_ms": event.duration_ms,
            "created_at": event.created_at.isoformat(),
        }

    @staticmethod
    def _same_event(
        existing: ResearchEvent,
        experiment_id: UUID,
        trial_id: UUID | None,
        event_type: str,
        event_status: str | None,
        tool_name: str | None,
        event_data: dict[str, Any],
        duration_ms: int | None,
    ) -> bool:
        return (
            existing.experiment_id == experiment_id
            and existing.trial_id == trial_id
            and existing.event_type == event_type
            and existing.event_status == event_status
            and existing.tool_name == tool_name
            and existing.event_data == event_data
            and existing.duration_ms == duration_ms
        )

    def record_event(
        self,
        experiment_id: UUID,
        event_type: str,
        trial_id: UUID | None = None,
        event_status: str | None = None,
        tool_name: str | None = None,
        event_data: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        event_id: UUID | None = None,
    ) -> dict[str, Any]:

        self._validate_uuid(
            experiment_id, "experiment_id", required=True
        )
        self._validate_uuid(trial_id, "trial_id")
        self._validate_uuid(event_id, "event_id")

        event_type = self._validate_string(
            event_type, "event_type", 64, required=True
        )
        event_status = self._validate_string(
            event_status, "event_status", 32
        )
        tool_name = self._validate_string(
            tool_name, "tool_name", 255
        )

        event_data = self._validate_event_data(event_data)
        self._validate_duration(duration_ms)

        event_id = event_id or uuid4()

        with self.session_factory() as session:
            with session.begin():
                experiment = ResearchExperimentRepository.get_by_id(
                    session,
                    experiment_id,
                )

                if experiment is None:
                    raise ValueError("Research experiment not found.")

                if trial_id is not None:
                    trial = ResearchTrialRepository.get_by_id(
                        session,
                        trial_id,
                    )

                    if trial is None:
                        raise ValueError("Research trial not found.")

                    if trial.experiment_id != experiment_id:
                        raise ValueError(
                            "The trial does not belong to this experiment."
                        )

                event, created = ResearchEventRepository.create(
                    session=session,
                    event_id=event_id,
                    experiment_id=experiment_id,
                    trial_id=trial_id,
                    event_type=event_type,
                    event_status=event_status,
                    tool_name=tool_name,
                    event_data=event_data,
                    duration_ms=duration_ms,
                )

                if not created and not self._same_event(
                    existing=event,
                    experiment_id=experiment_id,
                    trial_id=trial_id,
                    event_type=event_type,
                    event_status=event_status,
                    tool_name=tool_name,
                    event_data=event_data,
                    duration_ms=duration_ms,
                ):
                    raise ResearchEventIdempotencyConflictError(
                        "event_id already exists with different event data."
                    )

                result = self._serialize(event)
                result["created"] = created

            return result

    def list_experiment_events(
        self,
        experiment_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        self._validate_uuid(
            experiment_id, "experiment_id", required=True
        )
        self._validate_pagination(limit, offset)

        with self.session_factory() as session:
            events, total = (
                ResearchEventRepository.list_by_experiment(
                    session,
                    experiment_id,
                    limit,
                    offset,
                )
            )

            return {
                "events": [self._serialize(item) for item in events],
                "total": total,
                "limit": limit,
                "offset": offset,
            }

    def list_trial_events(
        self,
        trial_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        self._validate_uuid(trial_id, "trial_id", required=True)
        self._validate_pagination(limit, offset)

        with self.session_factory() as session:
            events, total = ResearchEventRepository.list_by_trial(
                session,
                trial_id,
                limit,
                offset,
            )

            return {
                "events": [self._serialize(item) for item in events],
                "total": total,
                "limit": limit,
                "offset": offset,
            }

    @staticmethod
    def _validate_pagination(limit: int, offset: int) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be an integer.")

        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("offset must be an integer.")

        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")

        if offset < 0:
            raise ValueError("offset must be zero or greater.")
