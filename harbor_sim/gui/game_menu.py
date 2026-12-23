"""The control strip's menu: how the rivals play, new game, who's who, rules and shortcuts."""

from __future__ import annotations

import os
import tkinter as tk
import webbrowser
from pathlib import Path

STEPPING = (("move", "After each move"), ("turn", "After each turn"), ("off", "Never: rivals play on by themselves"))
PACES = ((0.6, "Short"), (1.0, "Normal"), (1.6, "Long"))
RULES = Path(__file__).resolve().parents[1] / "HOW_TO_PLAY.md"


def open_menu(app, at) -> None:
    """Pops the menu up at a table point; its choices are the window's own commands."""
    menu = tk.Menu(app.root, tearoff=0)
    delay = tk.Menu(menu, tearoff=0)
    for ms in (0, 150, 300, 450, 600, 1000, 2000):
        delay.add_radiobutton(label=f"{ms / 1000:.2f} s" if ms else "No delay", variable=app.delay, value=ms)
    menu.add_cascade(label="Bot delay", menu=delay)
    wait = tk.Menu(menu, tearoff=0)
    for value, label in STEPPING:
        wait.add_radiobutton(label=label, variable=app.stepping, value=value, command=app.stepping_changed)
    menu.add_cascade(label="Wait for Next", menu=wait)
    pace = tk.Menu(menu, tearoff=0)
    for value, label in PACES:
        pace.add_radiobutton(label=label, variable=app.pace, value=value)
    menu.add_cascade(label="Reading time without Next", menu=pace)
    menu.add_command(label="Resume the bots" if app.paused.get() else "Pause the bots", command=app.toggle_pause)
    menu.add_separator()
    if app.session is not None and app.session.over:
        menu.add_command(label="Final scores", command=app.show_scores)
    menu.add_command(label="New game...", command=app.new_game)
    menu.add_command(label="Who's who", command=app.show_who)
    menu.add_command(label="Hide the speech bubbles" if app.talking.get() else "Show the speech bubbles",
                     command=app.toggle_talk)
    menu.add_checkbutton(label="Smoke, trucks and gulls", variable=app.lively, command=app.ambience.switched)
    menu.add_command(label="Rules", command=open_rules)
    menu.add_command(label="Keyboard shortcuts  (?)", command=app.show_shortcuts)
    app.menu = menu
    app.menu_entries = [("Pause", app.toggle_pause), ("New game...", app.new_game),
                        ("Who's who", app.show_who), ("Speech bubbles", app.toggle_talk), ("Rules", open_rules),
                        ("Keyboard shortcuts", app.show_shortcuts)]
    x, y = app.renderer.to_canvas(*at)
    app.post_menu(menu, app.canvas.winfo_rootx() + int(x - app.canvas.canvasx(0)),
                  app.canvas.winfo_rooty() + int(y - app.canvas.canvasy(0)))


def open_rules() -> None:
    path = RULES if RULES.is_file() else RULES.parent / "README.md"
    try:
        os.startfile(path)                       # type: ignore[attr-defined]  (Windows)
    except (AttributeError, OSError):
        webbrowser.open(path.as_uri())
