"""ORW-1475: entry point for the front end launcher (run in place of `uvicorn app:app ...`). The code is in src/fe_serve.py (see its docstring)."""
import sys

from src.fe_serve import *  # noqa: F401,F403  (tests and callers reach make_protocol_factory, add_listener, Handover, ... through this name)
from src.fe_serve import main

if __name__ == "__main__":
    sys.exit(main())
