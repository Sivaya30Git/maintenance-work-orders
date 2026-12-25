"""Errors used across the service. `code` values are safe to log and return."""


class RequestError(Exception):
    """The caller sent something invalid (HTTP 400)."""


class DependencyError(Exception):
    """SageMaker or Bedrock did not give a usable answer."""

    def __init__(self, code, retryable=False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class OutputRejected(Exception):
    """The foundation model's text must not be used."""

    def __init__(self, code, detail="", retryable=True):
        super().__init__(code)
        self.code = code
        self.detail = detail
        self.retryable = retryable
