class AppError(Exception):
    """Base application error."""


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""


class ForbiddenError(AppError):
    """Raised when an actor is not permitted to perform an action."""


class ValidationError(AppError):
    """Raised when domain validation fails."""
