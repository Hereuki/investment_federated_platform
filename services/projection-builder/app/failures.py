"""The two ways a build stops (api/projection-builder.md, 4 and 8)."""

FAIL_STEPS = ("policy", "select", "weight", "augment", "embed", "publish", "test")


class BuildFailed(Exception):
    """The build fails with a registry failure code (api/projection-builder.md, 8)."""

    def __init__(self, code: str, step: str, *, tests_failed: int = 0, failed_tests: list | None = None):
        super().__init__(code)
        self.code = code
        self.step = step if step in FAIL_STEPS else "publish"
        self.tests_failed = tests_failed
        self.failed_tests = failed_tests or []


class Retry(Exception):
    """A dependency went away after the schema existed: drop it and build the request again."""

    def __init__(self, dependency: str, step: str):
        super().__init__(dependency)
        self.dependency = dependency
        self.step = step
