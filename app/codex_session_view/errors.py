from __future__ import annotations


class SessionViewError(RuntimeError):
    """Base product error with a stable diagnostic code."""

    code = "internal_error"
    public_message = "Codex Session View failed. Retry."

    def __init__(self, detail: str = ""):
        super().__init__(detail or self.public_message)
        self.detail = detail or self.public_message


class AppServerError(SessionViewError):
    code = "app_server_error"
    public_message = "Could not read this Codex thread. Retry."


class AppServerBusy(AppServerError):
    code = "thread_busy"
    public_message = "Codex is still working. Retry after the turn completes."


class SummaryError(SessionViewError):
    code = "summary_failed"
    public_message = "Summary update failed. Retry."


class NotTrackedError(SessionViewError):
    code = "not_tracked"
    public_message = "Saved thread not found."
