from __future__ import annotations

import sys
from collections.abc import Callable

AFFIRMATIVE_RESPONSES: set[str] = {"y", "yes", "allow", "continue"}
DENIAL_RESPONSES: set[str] = {"n", "no", "deny", "cancel"}


def flush_stdin() -> None:
    """Flush any pending/stale input from standard input or OS console buffer."""
    if sys.platform == "win32":
        try:
            import msvcrt

            while msvcrt.kbhit():
                msvcrt.getch()
        except Exception:
            pass

    try:
        if hasattr(sys.stdin, "isatty") and sys.stdin.isatty():
            import select

            if sys.platform != "win32":
                while select.select([sys.stdin], [], [], 0)[0]:
                    sys.stdin.readline()
    except Exception:
        pass


class ConfirmationPath:
    """Dedicated, isolated confirmation path.

    Ensures that confirmation prompts cannot consume unrelated calculator input,
    voice transcriptions, desktop automation keystrokes, task outputs, or stale CLI buffers.
    """

    def __init__(self, input_fn: Callable[[str], str] | None = None) -> None:
        self._input_fn = input_fn

    def confirm(self, message: str, max_retries: int = 10) -> bool:
        """Prompt for user authorization.

        Accepts only explicit affirmative values ('y', 'yes', 'allow', 'continue')
        or explicit denial values ('n', 'no', 'deny', 'cancel').

        All other inputs (e.g. '125*25=', 'hello', 'open youtube', calculator expressions,
        voice transcriptions) are rejected with a warning and re-prompted.
        """
        flush_stdin()
        prompt_text = message if message.endswith(" ") else message + " "
        attempts = 0

        while attempts < max_retries:
            attempts += 1
            try:
                if self._input_fn is not None:
                    raw = self._input_fn(prompt_text)
                else:
                    raw = input(prompt_text)
            except (EOFError, KeyboardInterrupt, IndexError):
                print()
                return False

            clean = raw.strip().lower()

            if clean in AFFIRMATIVE_RESPONSES:
                return True
            if clean in DENIAL_RESPONSES:
                return False

            print(f"Invalid confirmation response '{raw.strip()}'. Please enter 'y' or 'n'.")

            # Non-interactive / exhausted stream safety break
            if not sys.stdin.isatty() and self._input_fn is None and not raw:
                return False

        return False


def confirm_action(message: str, input_fn: Callable[[str], str] | None = None) -> bool:
    """Standalone confirmation helper for CLI and permission managers."""
    return ConfirmationPath(input_fn=input_fn).confirm(message)
