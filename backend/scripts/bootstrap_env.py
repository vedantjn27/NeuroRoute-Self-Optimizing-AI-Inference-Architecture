"""Create a local environment file once, generating only the bootstrap admin key."""

import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    destination = ROOT / ".env"
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    content = template.replace("ADMIN_API_KEY=\n", f"ADMIN_API_KEY={secrets.token_urlsafe(48)}\n")
    try:
        with destination.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
    except FileExistsError:
        print("Existing backend/.env preserved; no credentials changed.")
        return
    print("Created backend/.env with a generated admin key. Fill account credentials locally.")


if __name__ == "__main__":
    main()
