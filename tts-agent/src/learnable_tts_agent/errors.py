"""Public error codes only; exception messages must never carry remote payloads."""


class AgentError(RuntimeError):
    def __init__(self, code, retryable=False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def http_failure(error):
    response = getattr(error, "response", None)
    return getattr(response, "status_code", None)
