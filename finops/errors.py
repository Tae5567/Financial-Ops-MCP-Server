# Error types the tools can raise. Each has a stable code the model (and tests) can rely on


class FinOpsError(Exception):
    code = "INTERNAL"
    retryable = False


class InvalidArgument(FinOpsError):
    """The request is wrong (bad range, future date). Fix the arguments."""
    code = "INVALID_ARGUMENT"


class NotFound(FinOpsError):
    """The thing asked about doesn't exist (unknown merchant)."""
    code = "NOT_FOUND"


class QueryTimeout(FinOpsError):
    """The query hit its time budget. Retrying as-is won't help; narrow the request."""
    code = "TIMEOUT"


class Unavailable(FinOpsError):
    """The database is missing, locked or unreachable. Retrying later may work."""
    code = "UNAVAILABLE"
    retryable = True


class Unauthenticated(FinOpsError):
    """No API key, or the key is unknown or revoked. The caller cannot fix this by itself."""
    code = "UNAUTHENTICATED"


class PermissionDenied(FinOpsError):
    """The caller is known, but their role or merchant scope does not allow this."""
    code = "PERMISSION_DENIED"