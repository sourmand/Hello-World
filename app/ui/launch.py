"""`uv run fire-tracker` starts the Streamlit app."""

import sys
from pathlib import Path


def main() -> None:
    from streamlit.web import cli

    app = Path(__file__).with_name("app.py")
    # Keep everything local: no usage stats, listen on localhost only.
    sys.argv = [
        "streamlit",
        "run",
        str(app),
        "--browser.gatherUsageStats=false",
        "--server.address=localhost",
        *sys.argv[1:],
    ]
    sys.exit(cli.main())


if __name__ == "__main__":
    main()
