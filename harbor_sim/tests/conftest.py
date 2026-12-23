"""What every test shares: a Tk that starts reliably, so a window test runs instead of being skipped."""
import pytest


@pytest.fixture(autouse=True)
def steady_tk(monkeypatch):
    """On Windows, Tk start-up fails now and then while pytest redirects the std handles, so try a few times."""
    try:
        import tkinter as tk
    except ImportError:
        return
    start = tk.Tk

    def patient(*args, **kwargs):
        for _ in range(9):
            try:
                return start(*args, **kwargs)
            except tk.TclError:
                continue
        return start(*args, **kwargs)
    monkeypatch.setattr(tk, "Tk", patient)
