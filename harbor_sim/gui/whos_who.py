"""The Who's who panel: every rival's character and what they seem to be up to."""

from __future__ import annotations

from .panels import Button, Panel, Row, Words


def whos_who(app) -> Panel:
    """Each rival's character and what they seem to be up to; it follows the game while it is open."""
    def rows() -> list[Row]:
        found: list[Row] = []
        for name, manner, now, habits in readings(app.session):
            found += [Words(name, "yellow", gap=4 if found else 0), Words(manner, "grey2", 6), Words(now, "white", 6),
                      Words(habits, "grey1", 6)]
        return [*found, Words("Based on what everyone at the table can see. When a rival names a number for a sealed bid, it "
                              "may be true or a bluff: some keep their word more than others.", "grey2", gap=6)]
    panel = Panel("Who's who", rows, lambda: [Button("Close", panel.close, "Esc", go=True)], modal=False, keep=True,
                  place=lambda size, edges: (edges[2] - size[0] - 2, 8))
    return panel


def readings(session) -> list[tuple[str, str, str, str]]:
    """For each rival: name, manner, what they seem to be up to, and how they bid."""
    found = []
    for seat in sorted(session.talk.speakers):
        reading = session.reading(seat)
        bluffs, true = session.talk.kept_word[seat]
        named = bluffs + true
        told = f" Named {named} bid{'s' if named > 1 else ''}: {true} true." if named else ""
        found.append((session.talk.names[seat], session.talk.personas[seat].manner,
                      f"{reading.now}: {reading.why}", reading.habits + told))
    return found
