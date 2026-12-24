"""The Who's who panel: every rival's character and what they seem to be up to."""

from __future__ import annotations

from .panels import Button, Panel, Row, Words


def whos_who(app) -> Panel:
    """Each rival's character and what they seem to be up to. It follows the game while it is open."""
    def rows() -> list[Row]:
        found: list[Row] = []
        for name, manner, now, habits, likes in readings(app.session):
            found += [Words(name, "yellow", gap=4 if found else 0), Words(manner, "grey2", 6), Words(now, "white", 6),
                      Words(habits, "grey1", 6), *([Words(likes, "white", 6)] if likes else [])]
        return [*found, Words("Based on what everyone at the table can see. What a rival says or promises may be true or a "
                              "bluff: some keep their word more than others.", "grey2", gap=6)]
    panel = Panel("Who's who", rows, lambda: [Button("Close", panel.close, "Esc", go=True)], modal=False, keep=True,
                  place=lambda size, edges: (edges[2] - size[0] - 2, 8))
    return panel


def readings(session) -> list[tuple[str, str, str, str, str]]:
    """For each rival: name, manner, what they seem to be up to, whom they like and distrust."""
    found = []
    for seat in sorted(session.talk.speakers):
        reading, (friends, foes) = session.reading(seat), session.likes(seat)
        likes = " ".join(f"{does} {' and '.join(them)}." for does, them in (("Likes", friends), ("Does not trust", foes)) if them)
        found.append((session.talk.names[seat], session.talk.personas[seat].manner,
                      f"{reading.now}: {reading.why}", reading.habits, likes))
    return found
