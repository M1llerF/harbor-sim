# Working on Harbor Sim

What a contributor needs to know: how the code is put together, the standards for the graphics, and the rule questions that are already answered.

## Architecture principle
Build reusable systems, not interactions coded case by case.
- Pieces and board locations are declared as configuration. One central system handles each concern: movement and transfers, payments, ownership, validation, turn progression, scoring and drag and drop.
- The game state is the single source of truth. The interface only reflects it, through `PlayerView` and engine events.
- The engine never imports the window code.
- Avoid abstraction nobody needs. Wherever behaviour repeats, find the shared part and make it one system.
- Before adding a feature, check whether it belongs in a shared system.

## The layers
Each layer builds on the ones above it.

| Layer | Where | What it does |
|---|---|---|
| Data | `components.py`, `state.py`, `zones.py`, `moves.py`, `decisions.py`, `events.py` | The pieces, the state, every place a piece can be, and what can happen |
| Rules | `engine/` | `apply(state, move)` plays a move or raises `IllegalMove` and leaves the state untouched. `step` does the same to a copy |
| Moves on offer | `movegen.py` | `legal_moves(state, pricing)` lists candidates. A `PricingPolicy` narrows choices with too many variants |
| What a seat may see | `view.py` | `observe(state, player)` hides rivals' cards and sealed bids. `determinize(view, rng)` fills them in at random for searching |
| Bots | `agents/`, `ai/` | They get a view and a list of moves, never the real state. `ai/native/` is a C++ copy of the rules, made for speed only |
| Talk | `parley.py`, `feelings.py`, `ai/talker.py`, `interact/small_talker.py` | Offers, promises and who kept them, outside the rules. The characters and who likes whom are two tables in `interact/table_talk.py` |
| Interaction | `interact/` | Guided actions, undo, turn recap, table talk and the review of your moves (`review.py`, with `ai/judge.py`), without a display |
| Window | `gui/` | Draws the state and turns input into the guided actions |

Rules that keep this working:
- Only `engine/ledger.py` changes counts of pieces, cash, loans or tokens. It checks first and records an event for every change.
- The Python engine is the authority. After a change to the rules, change `ai/native/engine.hpp` too. `tests/test_ai_native.py` plays whole games on both and compares every move.
- The golden traces in `tests/data/` replay recorded games move by move. Record them again (`python -m harbor_sim.tests.golden`) only after a deliberate change to the rules.
- Any edit in `ai/native/` compiles the library again at the next start, even an edit to a comment.
- The tutorial is a real game: `interact/lesson.py` sets the table, plays the rivals and holds the script as a table of steps (`STEPS`). A step is found from the state alone, so undo works. `gui/tutorial.py` only shows it.
- Hints for new players are one row each in `gui/hints.py`: the words, when they fit and what gets a frame. What a player knows is kept by `gui/settings.py`.
- Talk has one builder for every offer (`gui/offer_panel.py` over `interact/own_offer.py`) and one history for everybody (`interact/history.py`), read by the pages behind the company names (`gui/company_panel.py`). A new kind of promise is a row in `CHOICES` and a `Deed` with its words, never a panel of its own. A choice of several values has boxes to tick, a choice of one has none (`gui/choices.py`).
- To take away what others have agreed on (mostly to buy it first) breaks no promise, and no bot is told how to feel about it. The strong one plays it out like any other move, with the answer that it has seen from that player before (`answers` in `ai/people.py`). Its own answer is whatever wins most often in those games.
- With several people at one screen, nothing may be shown or done for somebody before they took the controls (`session.handing`).
- An action a player can take is one row of data in `interact/flows.py`. Mouse, menus and keys all drive the same flow.

## Graphics standards
These apply to all graphics. The drawing stays independent of the engine and the rules.

- **Logical resolution: 640 x 360.** The whole screen is composed on one grid of 640 x 360 logical pixels.
- **One pixel grid and density** for all artwork: boards, islands, ships, pieces and effects. Nothing is drawn at another density or scaled by another factor.
- **Whole number scaling with nearest neighbour filtering only:** 720p is 2x, 1080p is 3x, 1440p is 4x and 4K is 6x. Other window sizes use the largest whole factor that fits, centred.
- **All player boards have equal dimensions.** The table is two rows of cells, 148 logical pixels high, with a strait of 36 between them and a control strip of 28 at the bottom. Boards in the top row are mirrored, so that every quay faces the strait.
- **What matters for play is readable without zooming.** There is no zoom.
- **All text is pixel text**, drawn with `gui/lettering.py` or the font of the boards: labels, prices, cash, bids, counts, the control strip, dialogs and panels.
- **No excessive grain, dithering or repeating textures.**
- **Consistent proportions and one perspective** for all sprites: from above, with a slight lift.
- **A small master palette** (`gui/tools/pixel/art/master.py`). Every asset snaps to it, with as few colours as reasonable.
- **Highlights are pixel art too**, on the same grid. No smooth or dashed lines.
- **Calm movement.** Small scenes are occasional, and never several at once.
- **Supported displays:** 720p, 1080p, 1440p and 4K.

The window seats 3 or 4 players (`SEATS` in `gui/art_layout.py`). The engine, the bots and the arena also play with five, but the pixel table has no place for a fifth board yet.

### Looks
The table has four looks: day, dusk, night and dawn. Each is a fixed table in `gui/tools/pixel/art/looks.py` with one tone for every master colour, so art is drawn once, in day colours. Never paint a night colour by hand.

- Main night tones: deep water (17, 36, 75), asphalt (33, 38, 64), light grey (68, 73, 97), grass (23, 56, 58), sand (95, 95, 125), ink (10, 11, 22).
- Lit windows are (255, 214, 116). Lamps shine in their own colour, and the ground around them uses eight extra tones at dusk and eight at night.
- Crates, prices, money and company panels keep their day colours in every look.
- A new building tags its windows and lamps when it is drawn. A moving picture gets its look from `looks.apply`.

### Checking graphics
Judge visual work from pictures of the running game, not from the code. Two tools take them in a transparent window that does not get in the way:

```
python -m harbor_sim.gui.tools.film moves OUT        # one sheet for every kind of move
python -m harbor_sim.gui.tools.film life OUT         # one sheet for every small scene
python -m harbor_sim.gui.tools.turn_exam take OUT    # a fixed game, one picture for each turn
```

## Rule questions already answered
- A ship without cargo cannot sail to Container Island.
- You cannot produce in a way that ends the game on a turn in which you called the Bank.
- A turn ends by itself after 2 actions, unless the player can still repay a loan.
- Cash is open, because every payment can be seen. Only scoring cards and sealed bids are hidden, together with the loans taken for those bids.
- Random players can all go broke, and then the game never ends. `play_game(max_turns=...)` stops such games, and `finished` is then False.

## Text rules
Comments, docs and game text are plain: no semicolons, long dashes, arrows or curly quotes. `python -m harbor_sim.tools.check_text` finds them. Comments are short, and an inline comment is only for a reason that would surprise a reader.
