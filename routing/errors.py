class ApiError(Exception):
    """An error the view reports to the client as ``{"error": message}`` with ``status_code``."""

    status_code = 400

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class LocationValidationError(ApiError):
    status_code = 400


class InfeasibleRouteError(ApiError):
    status_code = 422


class RoutingError(ApiError):
    status_code = 502
