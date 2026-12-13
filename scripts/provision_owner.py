"""Issue a local, one-time setup code and send its digest to the API container over SSH."""

import argparse
import hashlib
import secrets
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", help="SSH destination for the Roundlab VM")
    args = parser.parse_args()
    directory = Path.home() / ".roundlab"
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / "owner-code.txt"
    if path.exists():
        raise SystemExit(f"An activation file already exists at {path}")
    code = secrets.token_urlsafe(24)
    with path.open("x", encoding="ascii") as file:
        file.write(code)
    try:
        subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                args.destination,
                "docker compose -f ~/projects/sf6-agent/docker-compose.yml exec -T api python -m app.setup_owner",
            ],
            input=hashlib.sha256(code.encode()).hexdigest() + "\n",
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError:
        raise SystemExit("Setup failed. Check the deployment before issuing another code.") from None
    print(f"Local activation file: {path}")


if __name__ == "__main__":
    main()
