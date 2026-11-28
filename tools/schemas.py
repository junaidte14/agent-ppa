from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from uuid import UUID
from typing import Any

def normalize_uuid(value: Any) -> UUID:
    if isinstance(value, UUID):
        return value

    if isinstance(value, str):
        unicode_dashes = (
            "\u2010",  # Hyphen
            "\u2011",  # Non-breaking hyphen
            "\u2012",  # Figure dash
            "\u2013",  # En dash
            "\u2014",  # Em dash
            "\u2212",  # Minus sign
            "\ufe58",
            "\ufe63",
            "\uff0d",
        )

        for dash in unicode_dashes:
            value = value.replace(dash, "-")

        return UUID(value)

    return value

class CalculatorInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid", 
        strict=True
    )
    
    expression: str = Field(
        min_length=1,
        max_length=200,
        description=(
            "A mathematical expression, for example "
            "(125 * 8) + 450"
        )
    )

class DateTimeInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True
    )
    
class TextAnalyzerInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True
    )

    text: str = Field(
        description="The text to analyze."
    )

class MessageInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True
    )

    recipient: str = Field(
        min_length=1,
        description="The intended message recipient."
    )

    message: str = Field(
        min_length=1,
        max_length=1000,
        description="The message to send."
    )

class CreateNoteInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    title: str = Field(
        min_length=1,
        max_length=255,
        description="A short title for the note.",
    )

    content: str = Field(
        min_length=1,
        description="The full content of the note.",
    )


class GetNoteInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    note_id: UUID = Field(
        description="The UUID of the note to retrieve.",
    )

    @field_validator("note_id", mode="before")
    @classmethod
    def validate_note_id(cls, value):
        return normalize_uuid(value)


class UpdateNoteInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    note_id: UUID = Field(
        description="The UUID of the note to update.",
    )

    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="The new note title, if changing it.",
    )

    content: str | None = Field(
        default=None,
        min_length=1,
        description="The new note content, if changing it.",
    )

    @model_validator(mode="after")
    def require_an_update(self):
        if self.title is None and self.content is None:
            raise ValueError(
                "At least one of title or content must be supplied."
            )

        return self

    @field_validator("note_id", mode="before")
    @classmethod
    def validate_note_id(cls, value):
        return normalize_uuid(value)


class DeleteNoteInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    note_id: UUID = Field(
        description="The UUID of the note to delete.",
    )

    @field_validator("note_id", mode="before")
    @classmethod
    def validate_note_id(cls, value):
        return normalize_uuid(value)

class ListNotesInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class SearchNotesInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)

    @field_validator("query")
    @classmethod
    def validate_query_not_blank(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Search query cannot be empty or whitespace.")

        return value