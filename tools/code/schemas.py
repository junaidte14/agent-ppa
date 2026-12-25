from pydantic import BaseModel, Field

class ListCodeFilesInput(BaseModel):
    path: str = Field(
        default=".",
        description=(
            "Directory path relative to the configured repository workspace. "
            "Use '.' for the repository root."
        ),
    )
    max_entries: int = Field(
        default=100,
        ge=1,
        le=300,
        description="Maximum number of directory entries to return.",
    )


class ReadCodeFileInput(BaseModel):
    path: str = Field(
        ...,
        min_length=1,
        description=(
            "File path relative to the configured repository workspace."
        ),
    )


class SearchCodeInput(BaseModel):
    query: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Literal text to search for in repository files.",
    )
    pattern: str = Field(
        default="*.py",
        min_length=1,
        max_length=100,
        description=(
            "Filename pattern to search. For example '*.py', '*.md', or '*'."
        ),
    )
    max_results: int = Field(
        default=50,
        ge=1,
        le=200,
        description="Maximum number of matching lines to return.",
    )


class GitStatusInput(BaseModel):
    pass


class GitDiffInput(BaseModel):
    staged: bool = Field(
        default=False,
        description=(
            "If true, inspect staged changes. Otherwise inspect unstaged changes."
        ),
    )
    max_chars: int = Field(
        default=20000,
        ge=1000,
        le=50000,
        description="Maximum number of diff characters to return.",
    )
