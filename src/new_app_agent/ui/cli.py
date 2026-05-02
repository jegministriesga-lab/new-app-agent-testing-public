"""`new-app-agent ui` — boots the local web server."""

from __future__ import annotations

import socket
import threading
import time
import webbrowser

import click
import uvicorn

from .server import create_app


def _pick_port(start: int = 8765, end: int = 8775) -> int:
    for port in range(start, end + 1):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise click.ClickException(f"no free port in range {start}-{end}")


@click.command("ui")
@click.option("--port", default=None, type=int, help="Pin a specific port.")
@click.option("--no-open", is_flag=True, help="Don't auto-open the browser.")
def ui_cmd(port: int | None, no_open: bool) -> None:
    """Start the local web UI."""
    chosen = port or _pick_port()
    url = f"http://127.0.0.1:{chosen}"
    click.echo(f"new-app-agent UI → {url}")

    if not no_open:
        # Delay slightly so uvicorn is up before the browser hits it.
        def _open():
            time.sleep(0.5)
            webbrowser.open(url)
        threading.Thread(target=_open, daemon=True).start()

    config = uvicorn.Config(
        create_app(), host="127.0.0.1", port=chosen, log_level="info",
    )
    server = uvicorn.Server(config)
    server.run()
