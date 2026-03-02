"""
git-brief — GitHub Repository Summarizer CLI.

Entry point for the command-line interface. Orchestrates data fetching
and AI summary generation with a live progress spinner.

Usage::

    python main.py --url https://github.com/tiangolo/fastapi
    python main.py --url https://github.com/psf/requests --output summary.md
"""

import argparse
import os
import sys
import threading
import time

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from github_client import fetch_repo_data
from summarizer import generate_summary

console = Console()


# ── Spinner helper ────────────────────────────────────────────────────────────

class _Spinner:
    """A simple console spinner that runs in a background thread.

    Uses ``sys.stdout`` directly (not Rich) to avoid thread-safety issues.
    Captured exceptions from within the ``with`` block are stored in
    ``self.exc`` and re-raised after the spinner stops.

    Args:
        message: Text to display next to the spinner.

    Example::

        sp = _Spinner("Fetching data…")
        with sp:
            result = some_long_operation()
        # sp.exc is None if successful; otherwise holds the exception
    """

    _FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

    def __init__(self, message: str) -> None:
        self._message = message
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._spin, daemon=True)

    def _spin(self) -> None:
        """Internal spinner loop. Runs in a daemon thread."""
        i = 0
        while not self._stop_event.is_set():
            frame = self._FRAMES[i % len(self._FRAMES)]
            sys.stdout.write(f"\r  {frame}  {self._message}")
            sys.stdout.flush()
            time.sleep(0.08)
            i += 1

    def __enter__(self) -> "_Spinner":
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        """Stop the spinner and erase the line.

        Args:
            exc_type: Exception type if raised inside the ``with`` block.
            exc_val: Exception instance.
            exc_tb: Traceback object.

        Returns:
            True to suppress the exception (we handle it ourselves).
        """
        self._stop_event.set()
        self._thread.join()
        # Erase the spinner line so Rich can print cleanly below it.
        sys.stdout.write("\r" + " " * (len(self._message) + 8) + "\r")
        sys.stdout.flush()
        # Store exception so caller can inspect it; suppress propagation.
        self._exc_type = exc_type
        self._exc_val  = exc_val
        return True  # suppress exception — we re-raise manually below


# ── CLI ───────────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    """Construct and return the argument parser for git-brief.

    Returns:
        A configured ``argparse.ArgumentParser`` instance.
    """
    parser = argparse.ArgumentParser(
        prog="git-brief",
        description="✨  Summarize any public GitHub repository with AI in seconds.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  python main.py --url https://github.com/tiangolo/fastapi\n"
            "  python main.py --url https://github.com/psf/requests -o summary.md\n"
        ),
    )
    parser.add_argument(
        "--url", "-u",
        required=True,
        metavar="URL",
        help="GitHub repository URL  (e.g. https://github.com/owner/repo)",
    )
    parser.add_argument(
        "--token", "-t",
        default=None,
        metavar="TOKEN",
        help=(
            "GitHub Personal Access Token — raises rate limit 60→5000 req/h "
            "(also read from $GITHUB_TOKEN)"
        ),
    )
    parser.add_argument(
        "--output", "-o",
        default=None,
        metavar="FILE",
        help="Write Markdown summary to FILE instead of printing to stdout",
    )
    return parser


def _die(msg: str) -> None:
    """Print an error message and exit with code 1.

    Args:
        msg: The error message to display (supports Rich markup).
    """
    console.print(f"\n[bold red]✗[/bold red]  {msg}")
    sys.exit(1)


def main() -> None:
    """Run the git-brief CLI.

    Parses command-line arguments, fetches repository data from GitHub,
    generates an AI-powered Markdown summary using Google Gemini, and
    either prints the result to the terminal or writes it to a file.

    Raises:
        SystemExit: With code 1 on any error; code 0 on success.
    """
    parser = _build_parser()
    args = parser.parse_args()

    # Allow $GITHUB_TOKEN as fallback for --token.
    token = args.token or os.getenv("GITHUB_TOKEN")

    # ── Banner ────────────────────────────────────────────────────────────────
    console.print(
        Panel.fit(
            "[bold cyan]git-brief[/bold cyan]  [dim]GitHub Repo Summarizer[/dim]",
            border_style="cyan",
        )
    )

    # ── Step 1: Fetch repository data ─────────────────────────────────────────
    repo_data = None
    sp = _Spinner("Fetching repository data from GitHub…")
    with sp:
        repo_data = fetch_repo_data(args.url, token=token)

    # Inspect what happened inside the spinner.
    if sp._exc_type is not None:
        exc = sp._exc_val
        if isinstance(exc, ValueError):
            _die(f"[bold]Invalid URL:[/bold] {exc}")
        elif isinstance(exc, FileNotFoundError):
            _die(f"[bold]Not found:[/bold] {exc}")
        elif isinstance(exc, PermissionError):
            _die(f"[bold]Access denied:[/bold] {exc}")
        else:
            _die(f"[bold]Unexpected error:[/bold] {exc}")

    owner = repo_data["owner"]  # type: ignore[index]
    repo  = repo_data["repo"]
    lang  = repo_data.get("language") or "unknown"
    files = len(repo_data.get("file_tree", []))

    console.print(
        f"[green]✓[/green] Fetched [bold]{owner}/{repo}[/bold] "
        f"([cyan]{lang}[/cyan], {files} files)"
    )

    # ── Step 2: Generate AI summary ───────────────────────────────────────────
    summary = None
    sp2 = _Spinner("Generating AI summary with Gemini…")
    with sp2:
        summary = generate_summary(repo_data)

    if sp2._exc_type is not None:
        exc = sp2._exc_val
        if isinstance(exc, EnvironmentError):
            _die(f"[bold]Configuration error:[/bold] {exc}")
        elif isinstance(exc, RuntimeError):
            _die(f"[bold]AI error:[/bold] {exc}")
        else:
            _die(f"[bold]Unexpected AI error:[/bold] {exc}")

    console.print("[green]✓[/green] Summary generated successfully!\n")

    # ── Step 3: Output ────────────────────────────────────────────────────────
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as fh:
                fh.write(summary)     # type: ignore[arg-type]
            console.print(
                f"[green]✓[/green] Summary saved to [bold]{args.output}[/bold]"
            )
        except OSError as exc:
            _die(f"[bold]Could not write file:[/bold] {exc}")
    else:
        console.print(
            Panel(
                Markdown(summary),    # type: ignore[arg-type]
                title=f"[bold cyan]{owner}/{repo}[/bold cyan]",
                border_style="cyan",
                padding=(1, 2),
            )
        )


if __name__ == "__main__":
    main()
