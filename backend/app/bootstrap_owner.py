"""Interactive command for creating the first StockWise AI owner."""

from __future__ import annotations

import getpass
import sys
from collections.abc import Callable, Sequence
from typing import TextIO

from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.security.config import get_auth_settings
from backend.app.services.bootstrap import BootstrapError, create_first_owner


def _session_factory():
    # Import lazily so importing the command for tests does not bind the default
    # application database or cause a connection to be opened.
    from backend.app.database import SessionLocal

    return SessionLocal


def main(
    argv: Sequence[str] | None = None,
    *,
    session_factory: Callable[[], Session] | None = None,
    input_fn: Callable[[str], str] | None = None,
    password_prompt: Callable[[str], str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Prompt securely and create the first owner without accepting CLI secrets."""
    output = stdout or sys.stdout
    errors = stderr or sys.stderr
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments:
        print("This command accepts no command-line arguments.", file=errors)
        return 2

    try:
        get_auth_settings()
    except ValidationError:
        print(
            "Set STOCKWISE_AUTH_ENVIRONMENT to development, test, or production.",
            file=errors,
        )
        return 2

    prompt_email = input_fn or input
    prompt_password = password_prompt or getpass.getpass
    try:
        email = prompt_email("Owner email: ")
        password = prompt_password("Owner password (input hidden): ")
        confirmation = prompt_password("Confirm owner password (input hidden): ")
        factory = session_factory or _session_factory()
        with factory() as session:
            owner = create_first_owner(
                session,
                email=email,
                password=password,
                password_confirmation=confirmation,
            )
        print(f"Owner account created for {owner.email}.", file=output)
        return 0
    except (EOFError, KeyboardInterrupt):
        print("Owner bootstrap cancelled.", file=errors)
        return 130
    except BootstrapError as exc:
        print(str(exc), file=errors)
        return 1
    except Exception:
        # Avoid printing exception text because database drivers and libraries
        # may include SQL, bound values, or other sensitive details.
        print("Owner bootstrap failed. No credentials or internal details were recorded.", file=errors)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
