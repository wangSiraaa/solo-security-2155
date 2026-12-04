"""Errors specific to temporary exhibition sign-line installation."""

from ..errors import SecurityError


class SignLineError(SecurityError):
    """Base class for a sign-line workflow refusal."""


class ReplacementNotApproved(SignLineError):
    """No active museum approval permits replacing the current sign."""


class AttestationMissing(SignLineError):
    """An old/new handler has not genuinely submitted their endorsement."""


class ArrowCoordinationMismatch(SignLineError):
    """The candidate arrow does not match the line's approved coordination."""


class ReadStopNotAllowed(SignLineError):
    """The location may not interrupt visitor reading in this slot."""


class RackUnavailable(SignLineError):
    """The requested rack cannot be used in the current slot."""


class ReceiptUnknown(SignLineError):
    """No handover receipt with that id exists."""


class RequestUnknown(SignLineError):
    """No replacement request with that id exists."""
