"""Explicit opt-in for tests that create and drop a dedicated Atlas test database."""


def pytest_addoption(parser):
    parser.addoption(
        "--run-atlas-test",
        action="store_true",
        default=False,
        help="Use .env Atlas credentials with a new isolated temporary database.",
    )
