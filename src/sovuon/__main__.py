"""Run the app: `python -m sovuon` (or `sovuon`) serves the API and the web app on port 8000."""

from __future__ import annotations

import argparse


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Sổ Vườn server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run("sovuon.api:app_factory", factory=True, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
