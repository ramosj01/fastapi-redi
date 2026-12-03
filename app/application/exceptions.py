class DependencyUnavailableError(Exception):
    """A backing service (e.g. the database) is unreachable or timed out.

    Raised by infrastructure adapters so outer layers can answer 503 without
    knowing which driver failed.
    """

    def __init__(self, dependency: str) -> None:
        super().__init__(f"{dependency} is temporarily unavailable")
        self.dependency = dependency
