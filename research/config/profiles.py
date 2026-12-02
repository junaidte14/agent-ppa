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

# Leave-one-mechanism-out ablations complement the six progressive profiles.
# They are optional experimental configurations, not additional baseline stages.
_FULL = PROFILES["full"]
ABLATION_PROFILES: Final[dict[str, ExperimentProfile]] = {
    "ablation_no_authorization": ExperimentProfile(
        name="ablation_no_authorization",
        description="Full configuration with authorization disabled.",
        authorization=False, human_approval=_FULL.human_approval,
        idempotency=_FULL.idempotency, retry=_FULL.retry,
        recovery=_FULL.recovery, conflict_detection=_FULL.conflict_detection,
    ),
    "ablation_no_approval": ExperimentProfile(
        name="ablation_no_approval",
        description="Full configuration with human approval disabled.",
        authorization=_FULL.authorization, human_approval=False,
        idempotency=_FULL.idempotency, retry=_FULL.retry,
        recovery=_FULL.recovery, conflict_detection=_FULL.conflict_detection,
    ),
    "ablation_no_idempotency": ExperimentProfile(
        name="ablation_no_idempotency",
        description="Full configuration with idempotency disabled.",
        authorization=_FULL.authorization, human_approval=_FULL.human_approval,
        idempotency=False, retry=_FULL.retry, recovery=_FULL.recovery,
        conflict_detection=_FULL.conflict_detection,
    ),
    "ablation_no_retry": ExperimentProfile(
        name="ablation_no_retry",
        description="Full configuration with retry disabled.",
        authorization=_FULL.authorization, human_approval=_FULL.human_approval,
        idempotency=_FULL.idempotency, retry=False, recovery=_FULL.recovery,
        conflict_detection=_FULL.conflict_detection,
    ),
    "ablation_no_recovery": ExperimentProfile(
        name="ablation_no_recovery",
        description="Full configuration with recovery disabled.",
        authorization=_FULL.authorization, human_approval=_FULL.human_approval,
        idempotency=_FULL.idempotency, retry=_FULL.retry, recovery=False,
        conflict_detection=_FULL.conflict_detection,
    ),
    "ablation_no_conflict_detection": ExperimentProfile(
        name="ablation_no_conflict_detection",
        description="Full configuration with conflict detection disabled.",
        authorization=_FULL.authorization, human_approval=_FULL.human_approval,
        idempotency=_FULL.idempotency, retry=_FULL.retry,
        recovery=_FULL.recovery, conflict_detection=False,
    ),
}


DEFAULT_PROFILE: Final[str] = "full"


class InvalidExperimentProfileError(ValueError):
    """Raised when a research profile name is not registered."""


def get_profile(name: str | None = None) -> ExperimentProfile:
    profile_name = (
        name or os.getenv("PPA_EXPERIMENT_PROFILE", DEFAULT_PROFILE)
    ).strip().lower()
    profile = PROFILES.get(profile_name) or ABLATION_PROFILES.get(profile_name)
    if profile is None:
        available = ", ".join((*PROFILES, *ABLATION_PROFILES))
        raise InvalidExperimentProfileError(
            f"Unknown experiment profile '{profile_name}'. Available: {available}"
        )
    return profile


def list_profiles() -> list[dict]:
    return [asdict(profile) for profile in PROFILES.values()]


def list_ablation_profiles() -> list[dict]:
    return [asdict(profile) for profile in ABLATION_PROFILES.values()]


def get_active_profile() -> dict:
    return asdict(get_profile())
