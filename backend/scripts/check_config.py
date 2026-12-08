"""Validate local configuration without exposing secrets or contacting providers."""

from pydantic import ValidationError

from app.config import Settings


def main() -> int:
    try:
        Settings()
    except ValidationError as exc:
        # Never print input or context: both can contain credentials.
        for error in exc.errors(include_input=False, include_context=False, include_url=False):
            field = ".".join(str(part) for part in error["loc"])
            print(f"{field}: configuration is missing or invalid ({error['type']})")
        return 1
    print("Configuration is valid. Network access and account permissions have not been tested.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
