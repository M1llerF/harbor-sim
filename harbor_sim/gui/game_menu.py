"""The control strip's menu: how the rivals play, new game, who's who, rules and shortcuts."""

from __future__ import annotations

from .hours import CHOICES
from .panels import Item, Panel, Pick, Row, Words, beside
from .strip_painter import TOP

STEPPING = (("move", "After each move"), ("turn", "After each turn"), ("off", "Never"))
PACES = ((0.6, "Short"), (1.0, "Normal"), (1.6, "Long"))
DELAYS = (0, 150, 300, 450, 600, 1000, 2000)
SWITCH = ((True, "On"), (False, "Off"))


def open_menu(app, at) -> None:
    """Pops the menu up at a table point, above the strip, whose buttons it never covers. Again closes it. Its choices
    are the window's own commands."""
    if app.menu is not None and app.menu.open:
        app.menu.close()
        return

    def leave_for(command):
        def go() -> None:
            menu.close()
            command()
        return go
    commands = [("New game...", app.new_game), ("Who's who", app.show_who), ("Learn to play", app.start_lesson), ("Rules", app.show_rules),
                ("Keyboard shortcuts", app.show_shortcuts), ("Quit", app.quit)]
    if app.session is not None and app.session.over:
        commands.insert(0, ("Final scores", app.show_scores))

    def rows() -> list[Row]:
        w = 112
        delays = sorted({*DELAYS, app.delay.get()})
        return [Pick("Wait for Next", STEPPING, app.stepping.get(), lambda v: (app.stepping.set(v), app.stepping_changed()), w),
                Pick("Time to read", PACES, app.pace.get(), app.pace.set, w),
                Pick("Bot delay", [(ms, f"{ms / 1000:.2f} s") for ms in delays], app.delay.get(), app.delay.set, w),
                Pick("Bots", ((False, "Playing"), (True, "Paused")), app.paused.get(), lambda _: app.toggle_pause(), w),
                Pick("Speech bubbles", SWITCH, app.talking.get(), lambda _: app.toggle_talk(), w),
                Pick("Offers and deals", SWITCH, app.bargaining.get(), lambda _: app.toggle_bargains(), w),
                Pick("Win bar", SWITCH, app.judging.get(), lambda v: (app.judging.set(v), app.gauge.switched()), w),
                Pick("Smoke, trucks, gulls", SWITCH, app.lively.get(),
                     lambda v: (app.lively.set(v), app.ambience.switched()), w),
                Pick("Time of day", CHOICES, app.hours.get(), lambda v: (app.hours.set(v), app.daytime.changed()), w),
                Pick("Hints for new players", SWITCH, app.hints.on, app.hints.switch, w),
                Words("", gap=-5),
                *(Item(label, leave_for(command), str(k)) for k, (label, command) in enumerate(commands, start=1))]
    menu = app.menu = Panel("", rows, modal=False, popup=True, place=beside(at[0], min(at[1], TOP)))
    menu.build()
    app.menu_entries = commands
    app.post_menu(menu, at)
