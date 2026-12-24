"""The small signs of a negotiation: the crate of any colour, everyone at the table, what became of a deal, where a
claim comes from, and a check box. Each is (rows, {key: master colour}), for `gui/pixels.py` pixels(*NAME).

A sign has its own dark edge, so it stands on any ground of the panels, and no two of them share a shape."""

INKS = {"k": "ink", "w": "white", "l": "grey1", "d": "grey3", "s": "steel", "r": "red", "g": "green", "b": "blue", "y": "yellow",
        "o": "orange", "t": "teal", "p": "pink"}


def _sign(*rows):
    return rows, {key: colour for key, colour in INKS.items() if any(key in row for row in rows)}


# The size of every small crate, in all five colours.
ANY_CRATE = _sign("kkkkkkkkkk", "kwwwwwwwwk", "kyyrrbbggk", "kyyrrbbggk", "kyyrrbbggk", "kkkkkkkkkk")
# Three people in company colours, on the field of a company's badge.
EVERYONE = _sign("...kkkk...", ".kkkwwkkk.", "kwwkwwkwwk", "kwwkwwkwwk", ".kkkkkkkk.", "ktkkookkpk", "ktkooookpk",
                 "ktkooookpk", "ktkooookpk", "kkkkkkkkkk")

# An offer: a speech bubble that waits, and one with a cross.
WAITING = _sign(".kkkkkkkkk.", "kwwwwwwwwwk", "kwkwwkwwkwk", "kwwwwwwwwwk", ".kkwwkkkkk.", "..kwk......", "..kk.......")
REFUSED = _sign(".kkkkkkkkk.", "kwwrwwwrwwk", "kwwrrwrrwwk", "kwwwrrrwwwk", "kwwrrwrrwwk", "kwwrwwwrwwk", ".kkwwkkkkk.",
                "..kwk......", "..kk.......")
# A deal: the sealed sheet, a tick, the sheet torn in two, the sand run out, not possible.
RUNNING = _sign("kkkkkkk..", "kwwwwwkk.", "kwdddwwwk", "kwwwwwwwk", "kwddddwwk", "kwwwwyywk", "kwdddyywk", "kwwwwwwwk",
                "kkkkkkkkk")
KEPT = _sign(".........kk", "........kgg", ".......kggk", ".kk...kggk.", "kggk.kggk..", ".kggkggk...", "..kgggk....",
             "...kgk.....", "....k......")
BROKEN = _sign("......kkkk.", "kkkk.krrrrk", "krrrk.krwwk", "krwwk.krrrk", "krrk.krrwwk", "krwk.krrrrk", "krrrk.krwwk",
               "krrrk.kkkkk", "kkkkk......")
EXPIRED = _sign("kkkkkkkkk", "kwwwwwwwk", ".kwssswk.", "..kwswk..", "...kwk...", "..kwswk..", ".kwyyywk.", "kwyyyyywk",
                "kkkkkkkkk")
LAPSED = _sign("..kkkkk..", ".klllllk.", "kllkkkllk", "klkkklllk", "klkkllklk", "klkllkklk", "kllkkkllk", ".klllllk.",
               "..kkkkk..")

# Where a claim comes from: they said it themselves, somebody said it about them, everybody could see it.
OWN_WORD = _sign("...kk.kk...", ".kkrrkrrkk.", "krrrrrrrrrk", "krwwwwwwwrk", "krrkkkkkrrk", ".krrrrrrrk.", "..kkkkkkk..")
HEARSAY = _sign("..kkkkk..", ".kwwwwwk.", "kwwkkkwwk", "kwkwwwkwk", "kkwkkwkwk", ".kkkwwkwk", "..kwwkwwk", "..kwwwwk.",
                "...kkkk..")
SEEN = _sign("....kkkkk....", "..kkwwwwwkk..", ".kwwwbbbwwwk.", "kwwwbbkbbwwwk", ".kwwwbbbwwwk.", "..kkwwwwwkk..",
             "....kkkkk....")

# A check box in front of a choice.
TICK_ON = _sign("yyyyyy", "yyyyky", "ykykky", "ykkkyy", "yykyyy", "yyyyyy")
TICK_PALE = _sign("dddddd", "d...ld", "dl.lld", "dlll.d", "d.l..d", "dddddd")          # only suggested
TICK_OFF = _sign("dddddd", "d....d", "d....d", "d....d", "d....d", "dddddd")
