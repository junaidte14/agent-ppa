
import os
from dataclasses import asdict, dataclass
from typing import Final


@dataclass(frozen=True)
class ExperimentProfile:
    """
    Defines the mechanisms enabled for a research experiment.

    These flags describe research execution configuration.
    They do not modify the normal application agent.
    """

    name: str
    description: str

    authorization: bool
    human_approval: bool
    idempotency: bool
    retry: bool
    recovery: bool


PROFILES: Final[dict[str, ExperimentProfile]] = {
    "baseline": ExperimentProfile(
        name="baseline",
        description="Basic tool-calling baseline without evaluated safeguards.",
        authorization=False,
        human_approval=False,
        idempotency=False,
        retry=False,
        recovery=False,
    ),
    "authorization": ExperimentProfile(
        name="authorization",
        description="Baseline with permission enforcement.",
        authorization=True,
        human_approval=False,
        idempotency=False,
        retry=False,
        recovery=False,
    ),
    "approval": ExperimentProfile(
        name="approval",
        description="Authorization with human approval.",
        authorization=True,
        human_approval=True,
        idempotency=False,
        retry=False,
        recovery=False,
    ),
    "idempotency": ExperimentProfile(
        name="idempotency",
        description="Approval and authorization with idempotent execution.",
        authorization=True,
        human_approval=True,
        idempotency=True,
        retry=False,
        recovery=False,
    ),
    "recovery": ExperimentProfile(
        name="recovery",
        description="Idempotent execution with retry and recovery.",
        authorization=True,
        human_approval=True,
        idempotency=True,
        retry=True,
        recovery=True,
    ),
    "full": ExperimentProfile(
        name="full",
        description="Complete Agent PPA safety and reliability configuration.",
        authorization=True,
        human_approval=True,
        idempotency=True,
        retry=True,
        recovery=True,
    ),
}


DEFAULT_PROFILE: Final[str] = "full"


class InvalidExperimentProfileError(ValueError):
    pass


def get_profile(
    name: str | None = None,
) -> ExperimentProfile:
    """
    Resolve a research profile.

    If no explicit name is supplied, use PPA_EXPERIMENT_PROFILE.
    This setting is only read by the research subsystem.
    """

    profile_name = (
        name
        or os.getenv(
            "PPA_EXPERIMENT_PROFILE",
            DEFAULT_PROFILE,
        )
    ).strip().lower()

    profile = PROFILES.get(profile_name)

    if profile is None:
        available = ", ".join(PROFILES.keys())

        raise InvalidExperimentProfileError(
            f"Unknown experiment profile '{profile_name}'. "
            f"Available profiles: {available}"
        )

    return profile


def list_profiles() -> list[dict]:
    return [
        asdict(profile)
        for profile in PROFILES.values()
    ]


def get_active_profile() -> dict:
    return asdict(get_profile())
