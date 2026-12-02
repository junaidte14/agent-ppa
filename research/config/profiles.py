import os
from dataclasses import asdict, dataclass
from typing import Final


@dataclass(frozen=True)
class ExperimentProfile:
    """Research-only configuration for a controlled execution profile."""

    name: str
    description: str
    authorization: bool
    human_approval: bool
    idempotency: bool
    retry: bool
    recovery: bool
    conflict_detection: bool = False


PROFILES: Final[dict[str, ExperimentProfile]] = {
    "baseline": ExperimentProfile(
        name="baseline",
        description="Tool execution without the evaluated safeguards.",
        authorization=False,
        human_approval=False,
        idempotency=False,
        retry=False,
        recovery=False,
        conflict_detection=False,
    ),
    "authorization": ExperimentProfile(
        name="authorization",
        description="Baseline with policy authorization enforcement.",
        authorization=True,
        human_approval=False,
        idempotency=False,
        retry=False,
        recovery=False,
        conflict_detection=False,
    ),
    "approval": ExperimentProfile(
        name="approval",
        description="Authorization enforcement with human approval.",
        authorization=True,
        human_approval=True,
        idempotency=False,
        retry=False,
        recovery=False,
        conflict_detection=False,
    ),
    "idempotency": ExperimentProfile(
        name="idempotency",
        description="Authorization, approval, and duplicate-side-effect prevention.",
        authorization=True,
        human_approval=True,
        idempotency=True,
        retry=False,
        recovery=False,
        conflict_detection=False,
    ),
    "recovery": ExperimentProfile(
        name="recovery",
        description="Idempotency, transient retry, and interruption recovery.",
        authorization=True,
        human_approval=True,
        idempotency=True,
        retry=True,
        recovery=True,
        conflict_detection=False,
    ),
    "full": ExperimentProfile(
        name="full",
        description="All safeguards, including conflicting-request detection.",
        authorization=True,
        human_approval=True,
        idempotency=True,
        retry=True,
        recovery=True,
        conflict_detection=True,
    ),
}

DEFAULT_PROFILE: Final[str] = "full"


class InvalidExperimentProfileError(ValueError):
    """Raised when a research profile name is not registered."""


def get_profile(name: str | None = None) -> ExperimentProfile:
    profile_name = (
        name or os.getenv("PPA_EXPERIMENT_PROFILE", DEFAULT_PROFILE)
    ).strip().lower()
    profile = PROFILES.get(profile_name)
    if profile is None:
        available = ", ".join(PROFILES)
        raise InvalidExperimentProfileError(
            f"Unknown experiment profile '{profile_name}'. Available: {available}"
        )
    return profile


def list_profiles() -> list[dict]:
    return [asdict(profile) for profile in PROFILES.values()]


def get_active_profile() -> dict:
    return asdict(get_profile())
