class TransientProviderError(RuntimeError):
    """A provider error that is safe to retry."""


class PermanentProviderError(RuntimeError):
    """The provider rejected a request before creating external work."""


class SubmissionUnknownError(RuntimeError):
    """A create request may have succeeded remotely and must not be repeated."""


class DeferredStage(RuntimeError):
    def __init__(self, delay_seconds: int) -> None:
        super().__init__(f"defer for {delay_seconds} seconds")
        self.delay_seconds = delay_seconds
