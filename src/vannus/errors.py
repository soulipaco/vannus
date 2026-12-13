"""Errors raised by Vannus (DESIGN §7.3).

A refused operation changes no state. The CLI maps invalid input or
configuration to exit code 2 and refusals (gate, digest, base, plan) to 3.
"""


class VannusError(Exception):
    """Base class of every Vannus error."""

    exit_code = 2


class ConfigError(VannusError):
    """Invalid configuration: catalog name, unknown key, value out of range."""

    exit_code = 2


class ValidationError(VannusError):
    """Invalid input: tool arguments, bundles, plan files, receipts."""

    exit_code = 2


class DigestMismatch(VannusError):
    """The digest given (or recorded) does not match the proposal's content."""

    exit_code = 3


class StaleBase(VannusError):
    """The proposal was built on a release that is no longer current."""

    exit_code = 3


class NotApproved(VannusError):
    """The proposal is not in the state the operation needs."""

    exit_code = 3


class HeldOutConsumed(VannusError):
    """A plan lists a held-out task that was already consumed."""

    exit_code = 3


class PlanMissing(VannusError):
    """The measurement plan file does not exist."""

    exit_code = 3


class PlanChanged(VannusError):
    """The plan file differs from the one recorded at its first run."""

    exit_code = 3


__all__ = [
    "VannusError",
    "ConfigError",
    "ValidationError",
    "DigestMismatch",
    "StaleBase",
    "NotApproved",
    "HeldOutConsumed",
    "PlanMissing",
    "PlanChanged",
    "OutOfOrder",
]


class OutOfOrder(VannusError):
    """``release publish`` refused: an overlapping proposal that comes first in
    the publish order (answers, verified corrections, checked claims, claims
    with work references) is gated or approved and must be published or
    decided first (phase 1c)."""

    exit_code = 3
