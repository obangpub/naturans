"""naturans studio: a local app, shown in the web browser, for growing, exploring, rendering,
and making things without writing code.

It needs the studio extra (``naturans[studio]``), which installs NiceGUI. The forms module
needs nothing beyond naturans itself.
"""

DEFAULT_PORT = 8765
LOCAL_HOST = "127.0.0.1"


def run(port: int = DEFAULT_PORT, show: bool = True) -> None:
    """Start the studio on this machine and, if show, open it in the web browser.

    The studio listens only to this machine (127.0.0.1), so other computers on the network
    cannot open it."""
    try:
        from nicegui import ui
    except ImportError as error:
        raise SystemExit(
            'the studio needs the studio extra: uv tool install "naturans[studio]", or '
            'uv add "naturans[studio]" in a project'
        ) from error
    from naturans.studio.app import root

    ui.run(root, host=LOCAL_HOST, port=port, show=show, reload=False, title="naturans studio")
