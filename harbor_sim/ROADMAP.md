# harbor_sim roadmap

The goal is to find strong strategies for this economic shipping board game by self-play. The rules engine is finished and tested. Four phases follow, each done by one agent, in order. Each agent reads this file first and appends a handoff note to the end of it when done.

## What exists
- `components.py`: game data. `state.py`: board state and `setup_game`.
- `engine/`: the rules. `apply(state, move)` checks a move against `state.pending` and changes the state; `step(state, move)` does the same to a copy. It raises `IllegalMove` and leaves the state untouched on a bad move.
- `moves.py`: frozen move types. `decisions.py`: `Choose*` pending decisions, each naming its `actor`.
- `movegen.py`: `legal_moves(state, pricing)`, a candidate list that a `PricingPolicy` narrows.
- `agents/`: `Agent` protocol, `RandomAgent`. `play.py`: `play_game` returns a `GameRecord` (`finished`, `scores`, `moves`).
- `engine/scoring.py`: `final_scores`, `winners`.
- `view.py`: `observe(state, player) -> PlayerView` (what one seat sees) and `determinize(view, rng)`. Agents get views only (Phase 2).
- `tests/`: run `python -m pytest harbor_sim/tests -q` from the parent folder. It takes about 15 s.
- The rulebook text is in the PDF in the parent folder. Read it with pymupdf if you need a rule.

Known facts:
- Random play stalls in roughly 10–20% of games. Every player ends up broke with 2 loans and can't pay the $1 wage, so the game can never end. `play_game(max_turns=...)` stops these games, and `finished` is then False.
- A move takes about 4 ms. `GameState.clone()` is a plain `deepcopy`.
- Scoring cards D and E in `components.py` are inferred. Leave them as they are.
- Rule interpretations already made, which you should keep:
  - You can't sail to Container Island with an empty ship.
  - Produce is illegal after a Call Bank in the same turn if it would end the game.
  - A turn ends automatically after 2 actions unless the player can still repay a loan.

## Rules for every phase
- Work only inside `harbor_sim/`. Python 3.14. Use only the standard library and numpy; install nothing.
- Code style: readable names and small functions. Comments only where a rule is surprising or a value is inferred. No section-banner comments in new code.
- Never change game rules or semantics. If you find a real rules bug, fix it with a test that shows it, and record it in your handoff note.
- Do not create files outside `harbor_sim/`. Long runs write their output under `harbor_sim/runs/`.
- Finish with the full test suite passing. Then append a `## Handoff: Phase N` section to this file, saying:
  - what you built and its public API;
  - measured results;
  - decisions you made;
  - known issues.

## Phase 1: Fast clone and hot paths
Goal: make simulated games much cheaper, so later search can afford thousands of games.
- Before changing anything, record a golden trace: the full move sequence for a fixed set of seeded random games (3, 4 and 5 players). Save it under `tests/data/`. Add a test that replays it and checks the moves and final scores are identical. Behaviour must not change.
- Replace `GameState.clone()` with a hand-written copy. Copy every Counter, list and dict; the frozen dataclasses can be shared. Add tests that a clone equals the original and shares no mutable objects with it.
- Profile random games with cProfile and speed up the hot paths (movegen, `District.contents`, `check_invariants` is test-only). Do not lose readability for small gains.
- Add `bench.py` (`python -m harbor_sim.bench`) reporting clone time, moves per second and games per minute. Report before and after numbers.
- Target: clone at least 5x faster and whole random games at least 2x faster.

## Phase 2: Per-player view (hidden information)
Goal: agents decide only on what their seat can see.
- What is hidden:
  - opponents' scoring cards;
  - sealed delivery bids not yet revealed, both normal and runoff bids;
  - bluff card use.
- Cash is NOT hidden. Every payment is made in the open, so a player with perfect memory knows everyone's cash.
- Add `view.py` with `observe(state, player) -> PlayerView`, a read-only snapshot with hidden fields removed. It must be cheap, since it is made every decision.
- Add `determinize(view, rng) -> GameState`: a full state consistent with the view. Opponents get random scoring cards drawn from the cards the viewer doesn't hold. Pending sealed bids are left unrevealed, so the search simply sees no bids made yet. It is used later for sampling-based search.
- Change the `Agent` protocol to `choose(view, moves)`. `play_game` must pass views only, never the real state. Update `RandomAgent`.
- Tests:
  - nothing hidden leaks through a view;
  - a determinized state passes `check_invariants()`;
  - legal moves for the viewer's decision are the same in the real and determinized states;
  - the golden trace still replays.

## Phase 3: Heuristic agent and tournament
Goal: a strong, tunable rule-based agent, and a fair way to measure agents.
- Add `agents/heuristic.py`, with every tunable number in one `HeuristicParams` dataclass. It should cover at least:
  - a state value: cash, plus the expected value of island containers under the agent's own card (account for the most-common-colour discard and the two-value colour), plus leftover values, plus a value for production capacity and stored stock, minus loans;
  - a one-ply choice among candidate moves, using that value with `step` on a determinized state;
  - pricing: where to put containers in factory and harbor lots, via a richer `PricingPolicy` than `SimplePricing`;
  - delivery bidding: what the cargo is worth to this agent, times a bid fraction, with bluff-free amounts;
  - accept or buy out, Bank auction participation, and when to build, borrow and repay.
- The agent must use only its `PlayerView`.
- Add `tournament.py` (`python -m harbor_sim.tournament`). It plays many seeded games with seats rotated, at 3, 4 and 5 players, in parallel across CPU cores with multiprocessing. It reports:
  - win rate, mean score and mean margin, each with a 95% confidence interval;
  - the stall rate.
- Targets:
  - The heuristic agent beats RandomAgent in over 95% of games.
  - Games between heuristic agents finish, with a stall rate under 2%.
  - Each game takes about a second or less.
- Put the measured numbers in the handoff.

## Phase 4: Strategy search and report
Goal: find which strategies win, and explain them.
- Add `search/evolve.py`: an evolutionary search (CMA-ES style or a simple GA, using numpy) over `HeuristicParams` by self-play.
  - Fitness is measured against a mix of the current population, a hall of fame of past bests, and the hand-tuned default.
  - Use common random seeds across candidates, multiprocessing, and checkpoints in `harbor_sim/runs/` so a run can resume.
  - Cap total wall-clock time with a flag; the default is about 3 hours.
- Run it on 4 players, standard length, the main case. If time allows, run short checks at 3 and 5 players.
- Validate the best parameters in a fresh tournament on new seeds, against the default heuristic and RandomAgent.
- Write `harbor_sim/runs/strategy_report.md`, covering:
  - the best parameters and how they differ from the default;
  - validated win rates with confidence intervals;
  - ablations: reset one parameter group at a time to default and measure the loss, showing which levers matter;
  - plain-language strategy lessons, such as how to price, when to deliver, how much to bid, and whether to use the Bank and loans;
  - the limits of the method.

## Phase 5: Desktop GUI to play against the bots
Goal: a human plays a full game against heuristic bots in a window.
- `gui/` package, launched with `python -m harbor_sim.gui`, built on tkinter (stdlib). (First version drawn with code-only shapes; superseded by Phase 6, which uses the user's own component artwork. The user owns that artwork and has authorized its use.)
- Setup screen: number of players (3–5), game length, the human's seat, the bot for each other seat (heuristic default, evolved best from `runs/` if present, random), and a seed.
- Main window:
  - every player's factories, warehouses, harbor and factory lots with prices, ship position and cargo, island holdings, cash and loans;
  - the Bank lots and any auctions;
  - the supply;
  - the human's own scoring card, and only that, since the GUI shows the human's `PlayerView` and never the real state;
  - a scrolling log of every move in plain words.
- Human input comes from `legal_moves` for the human's view: action buttons, then a filtered list of matching moves with readable descriptions. Add a lot editor for Produce, Reprice, FactoryPurchase and the container bids, so the human can build layouts beyond what `SimplePricing` offers. Every move goes through `apply`, which shows any `IllegalMove` reason.
- Bots move automatically with a short visible delay, which the user can change. Delivery bids from bots stay hidden until they are revealed under the rules.
- At game end, show the score breakdown for every player (`final_scores`).
- Keep the GUI separate from the engine: no rules logic in `gui/`. Model and description helpers live in pure functions that can be tested without a display (`gui/describe.py`, for example). Add headless tests for those helpers. Make sure the window launches and a bot-only game can run to the end without a human, behind a `--demo` flag.

## Architecture principle (applies to Phases 7–9 and all later work)
Build reusable systems, not interactions coded case by case.
- Pieces and board locations are declared as configuration. One central system handles each concern: movement and transfers, payments, ownership, validation, turn progression, scoring and drag-and-drop.
- The game state is the single source of truth. The interface only reflects it, through `PlayerView` and engine events.
- The engine never imports the GUI.
- Avoid abstraction nobody needs. Wherever behaviour repeats, find the shared part and make it one system.
- Before adding a feature, check whether it belongs in a shared engine system.

The full approved plan, with diagrams, is saved at `C:/Users/Equus/.claude/plans/synchronous-leaping-bachman-of-274682f4-8833-48b9-bdf8-025290f68bb4.md`. Read it.

## Graphics standards (permanent, project-wide; set by the user on 2026-12-21)

These apply to all graphical work from now on. The rendering system stays independent of the game engine and mechanics.

- **Logical resolution: 640 x 360.** The whole game screen is composed on one 640 x 360 logical pixel grid.
- **One pixel grid and density** for all artwork: boards, islands, ships, pieces, effects. No asset is drawn at a different density or scaled by a different factor.
- **Integer scaling with nearest-neighbour filtering only:** 720p = 2x, 1080p = 3x, 1440p = 4x, 4K = 6x. Other window sizes use the largest whole factor that fits, centred.
- **All player boards have equal dimensions.**
- **Gameplay-critical information is readable without zooming.** There is no zoom.
- **All text on the table is pixel text** (the pixel font on the 640 x 360 grid, scaled with everything else): board and island labels, prices, cash, bids, counts. No smooth text over the art (user, 2026-12-21). Native-resolution text is only for the control strip and pop-up panels, if needed at all.
- **No excessive grain, dithering or repetitive environmental textures.**
- **Consistent sprite proportions and one artistic perspective** (top-down with a slight lift) across all assets.
- **A small master palette:** every asset snaps to it; as few colours as reasonable.
- **Supported displays:** 720p, 1080p, 1440p and 4K.

## Phase 6: (superseded by Phases 7–9)

## Phase 7: Engine shared systems
Goal: one zone registry, one ledger and one event stream under every rule, with identical behaviour.
- **`zones.py`:**
  - `ZoneId(kind, owner, key)` is frozen. Kinds:
    - `SUPPLY`, `FACTORY_LOT`, `HARBOR_LOT`, `SHIP`, `ISLAND`;
    - `BANK_LOT`, `BANK_HOLDING`, `BANK_BID`, `IN_HAND`;
    - `FACTORY_TRACK`, `WAREHOUSE_TRACK`, `DOCK`.
  - A `ZONE_KINDS` table gives each kind: the piece kinds it accepts, a resolver to the underlying Counter or field of the typed state, a capacity group with its limit (counting reserve tokens), an owner role, a leftover value at scoring (moved from `components.py`) and its visibility.
  - `zones_of(state)` enumerates every zone. It replaces the hand-written lists in `containers_everywhere`, `check_invariants` and `render.py`.
  - Keep the typed state (`District`, `Ship`, `OffshoreBank`…). Zones address it and do not replace it.
- **`ledger.py`:** the ONLY code that changes piece, cash, loan or token counts.
  - `transfer(src, dst, bag)`;
  - `arrange` (district layout or reprice);
  - `pay(payer, payee, amount)`, where an account is a player, the supply/Bank or a Bank cash lot;
  - `build`, `borrow`, `repay` and `move_ship`;
  - shared predicates: `can_afford`, `has_room`, `holds`, `is_opponent`.
  - Every change emits an event.
- **`events.py`:** frozen event dataclasses: `ContainersMoved`, `CashPaid`, `Built`, `ShipMoved`, `LoanChanged`, `BidSealed`, `BidsRevealed`, `AuctionWon`, `TurnStarted` and `GameOver`.
  - `state.journal` is a list or `None`. It is `None` in search and rollouts, so they pay nothing, and `clone()` does not copy it.
  - `apply` returns the move's events. Sealed bids must not leak through events into a `PlayerView`: put a visibility field on the event, and `observe` filters by it.
- Rewrite the handlers in `engine/actions.py`, `engine/bank.py` and `engine/delivery.py`. Each keeps the `require`-then-mutate shape, makes only ledger calls, and keeps only its genuinely move-specific rules.
- `flow.advance` becomes a `Stage → resolver` table. `scoring.py` reads values through zones.
- Unchanged public APIs: `Move` and `Decision` types, `legal_moves`, `observe`/`determinize`, the agents, search and tournament.
- Verification:
  - the golden trace replays exactly;
  - the full suite passes;
  - `check_invariants` is rebuilt on `zones_of`;
  - ledger unit tests: refusal changes nothing, and events match the state diff;
  - speed: `bench.py`, plus a 4-player heuristic tournament timing, no more than about 10% slower before vs after, with the journal off.

## Phase 8: Interaction layer (headless)
Goal: drag-and-drop logic as configuration plus one generic system, with no tkinter.
- **`interact/pieces.py`:** a `PIECE_KINDS` table:
  - pieces: container by colour, factory by colour, warehouse, ship, cash, loan card, auction token, bid marker;
  - per kind: sprite key, fungible, draggable.
- **`interact/specs.py`:**
  - one `MoveSpec` per spatial move type: a gesture pattern (source zone kind and owner role to destination zone kind and owner role) plus a small `build(draft) -> Move`;
  - a `CONTROLS` table for moves that aren't spatial: EndTurn, loans, Accept/BuyOut, delivery bid (amount and loans), and the cash Bank bid amount.
- **`interact/draft.py`:** `Draft(view, decision)`.
  - `try_gesture(piece, src, dst)` returns ok or a reason. It checks that the zone accepts the piece, capacity in the preview state, that some spec for the current decision allows the pattern (from `ANSWERS`), and ownership and role.
  - A live preview through the ledger on a clone of the view, plus `cost`, `undo`, `clear` and `compose() -> Move`.
  - The engine's `apply` remains the final judge.
- **`interact/session.py`:** moved from `gui/session.py`. The log is built from events, so `describe` becomes event phrasing.
- Verification:
  - **Round trip:** for every move in random and heuristic games, replay its journal events as gestures or controls. `compose()` must give a move that `apply` accepts with an identical resulting state.
  - **Hidden information:** draft and log built from a `PlayerView` never expose opponents' cards or sealed bids.

## Phase 9: Photo GUI
Goal: the game looks like the physical board game, built from the user's own photos, which they own and have authorized.
- **Assets:** `gui/tools/prepare_assets.py` uses Pillow at build time only. It works from `Container Game Photos.zip` in the parent folder: trims each image, pre-scales it, and writes PNGs to `gui/assets/`. At runtime the game uses only tkinter's `PhotoImage`.
- **`gui/scene.py`:** pure data plus geometry.
  - `SCENE` maps zone kind and owner to a board image, a normalized rectangle and a `SlotLayout` giving snap positions;
  - the table arrangement places the human's board largest;
  - `layout(view) -> list[Sprite]` is pure and tested.
- **Renderer, drag and animation:**
  - `gui/renderer.py` draws the sprites, highlights accepting zones, and overlays counts, cash and loans.
  - `gui/drag.py` is one `DragController`: press, hit-test, follow the pointer, highlight targets, then on release snap or animate back with the reason.
  - `gui/animate.py` turns events into tweens.
  - A side panel holds the draft summary and cost, Confirm, Undo and Clear, and the generated `CONTROLS`.
- Delete every `EditorDialog` subclass and `TablePainter`. Keep the setup and end dialogs, the bot delay and pause, `--demo`, `--auto-close` and hidden information.
- Verification:
  - the demo completes;
  - screenshots at the start, middle and end of a game, checked by eye;
  - a scripted drag sequence (Produce, a purchase, a sail, a bid) runs through the `DragController` handlers;
  - `HOW_TO_PLAY.md` is updated.

## Phases 10–12: Guided play (approved plan)
The full plan is at `C:/Users/Equus/.claude/plans/synchronous-leaping-bachman-of-274682f4-8833-48b9-bdf8-025290f68bb4.md`. Read it before starting any of these phases.

Rules the user set:
- **Guided actions.** An action follows its steps on the player-aid card. Automatic parts happen by themselves, for example Produce pays the wage and makes the containers. The player makes only the real choices: prices, which containers, where to sail, which lot, how much to bid. Players may never drop containers anywhere they like.
- **Three equivalent ways to act:** move pieces, click the card (`instruction_graphic.png`, the user's own art), or click a board place and choose from a menu. All three only select and fill in one shared `ActionFlow`, through one `ActionCatalog`.
- **Turn confirmation.** Moves are not confirmed one by one. Your turn is an undoable transaction. End turn is confirmed, and so is any action that hands a decision to another player.
- **Table layout.** It follows the real table: the islands in the middle, and boards around them facing the centre, so opponents' boards are rotated. Ships turn as they sail and dock nose-in at board notches, the Container Island's left bay and the Off-Shore Bank's right bay.
- **Bank auctions** are opened by dragging the auction token onto a Bank lot. There are no lot buttons.
- **The engine does not change.**

### Phase 10: Flows, catalog, turn transaction (headless)
- New modules: `interact/flows.py` (`ActionFlow` with `Auto`/`Choose`/`Place` steps declared as data), `interact/catalog.py` (`by_action`, `at_zone`, `for_drag`) and `interact/turn.py` (`TurnTransaction`: checkpoint, undo, commit points).
- Rework `interact/draft.py` and `interact/specs.py` into the step validator, and `interact/session.py` to own the flow and turn objects.
- Tests:
  - every legal move in sampled games is reachable through the catalog and flows, giving an identical state;
  - Produce cannot place containers outside its tray or lots;
  - undo restores the exact checkpoint;
  - bots never act on uncommitted states;
  - commit points trigger correctly;
  - the hidden-information tests still pass.
- The Phase 9 GUI may be minimally adapted, or temporarily drive flows, so the suite stays green.

### Phase 11: Table layout, transforms, berths, rotated assets, ship animation
- `Placement(x, y, rotation, scale)` per board and island. Seats face the centre for 3, 4 and 5 players, with the human at the bottom.
- One `transform`/inverse handles hit-tests, snaps and sprites.
- `Berth(anchor, heading)` lists for the board notches and both island bays, plus ocean berths. Auction-token drop zones on the Bank lots.
- `prepare_assets.py`: 0/90/180/270 rotations for boards and pieces, 24 ship headings with cargo, and `instruction_graphic.png` from the parent folder. Budget about 40 MB.
- Ship animation: turn, glide, then dock nose-in.
- Tests: transform and inverse round trip; every zone and berth hit-tests correctly for every seat count and human seat; snaps stay inside rotated regions.
- Screenshots checked by eye.

### Phase 12: Three input methods and confirmations
- `gui/aid.py`: the card under the human's board, with `AID_HOTSPOTS`, dimmed unavailable panels with reasons, and the turn-steps banner.
- Board-click popups from `at_zone`. Drags start or advance flows via `for_drag`.
- The side panel shrinks to: current flow step, Done, Undo, End turn, log, bot speed. Confirm dialogs at commit points.
- Tests: one scripted turn played three ways (card, board click, drag) reaches identical states.
- Screenshots; `HOW_TO_PLAY.md` updated.

## Handoff: Phase 1
What was built:
- `GameState.clone()` is now a hand-written copy. Each mutable class in `state.py` (`District`, `PlayerBoard`, `Ship`, `Player`, `Auction`, `OffshoreBank`, `Supply`, `TurnState`, `DeliveryAuction`) has a `clone()` that copies every Counter, list and dict; frozen values (`pending` decisions, scoring cards, enums) are shared. `state.copy_counter(c)` is a fast `Counter(c)` that keeps key order and zero counts. `step()` uses `clone()` as before.
- `python -m harbor_sim.bench [--games N --rounds R --states S]` reports clone time, moves per second and games per minute on seeded random games (3–5 players, standard length, max 300 turns, fastest of R rounds, since this machine's timing is noisy).
- `tests/golden.py` plays 27 seeded random games (3/4/5 players × short/standard/extended × seeds 0–2, max 300 turns). `tests/data/golden_trace.json` was recorded before any engine change. It holds every move, a SHA-256 of every legal-move list offered, the final scores and a SHA-256 of `repr(final state)`. `tests/test_golden.py` replays each game twice, once through `apply` and once through `step` (so through `clone`), and checks all of these. Regenerate it with `python -m harbor_sim.tests.golden` only after a deliberate rules change.
- `tests/test_clone.py` walks the object graph of about 1,300 sampled states (all decision types, runoffs, two Bank auctions at once, finished games). It checks that the clone has the same structure as the original, dict order included, and shares no mutable object with it, and that mutating the clone leaves the original unchanged. It also checks that states never alias mutable objects, so a field-by-field copy is exactly what deepcopy would give. The walker fails on any type it doesn't know, so a new mutable field of a new kind breaks the test until it is handled.
- `tests/test_movegen.py` checks `SimplePricing.layouts` and `purchases` against the pre-Phase-1 implementations on random districts.

Hot-path changes (all output-identical; the golden legal-move hashes prove the candidate lists are unchanged, order included):
- `components.Color.__hash__ = str.__hash__`. Enum's default hash runs in Python, and every Counter lookup by colour paid for it. It now also agrees with `Color.RED == "red"`.
- `SimplePricing.layouts` is memoised (`lru_cache`) on (colour counts, prices). `purchases` builds prefixes incrementally, stops at the budget and skips repeats (`legal_moves` already removed them). `District.contents()` no longer goes through `Counter.update`. Movegen computes loop-invariant values (stored contents, room, current layout, opening container bids) once.

Measured (`python -m harbor_sim.bench`, interleaved runs against an untouched copy of the original code, median of 3):
| | before | after | speed-up |
|---|---|---|---|
| clone | 440 us | 29.5 us | 14.9x |
| moves/second | 2,396 | 5,381 | 2.25x |
| games/minute | 368 | 828 | 2.25x |

Each round ran on the same machine; across rounds the before figures ranged 1,969–2,435 moves/s and the after figures 5,248–5,447. A random move now costs about 0.2 ms: about 80% is `legal_moves`, 15% `apply`, 5% the agent. `check_invariants` is untouched, since only tests use it.

Decisions:
- `clone()` doesn't preserve aliasing between mutable objects, which deepcopy does. It doesn't need to, because no reachable state has any (tested). If a later phase makes two fields share one Counter or list, `test_states_have_no_aliased_mutable_objects` fails.
- `SimplePricing.layouts` returns an iterator over a cached tuple, so `Lots` objects are shared between moves. They are frozen, so this is safe.

Known issues and notes for later phases:
- Adding a field to any state dataclass means adding it to that class's `clone()`. `test_clone.py` catches a missed mutable field, and a scalar field that differs from its default in the sampled states.
- The golden trace depends on `RandomAgent`, `SimplePricing` and `legal_moves` order. Phase 2 changes `Agent.choose` to take a view. Keep `RandomAgent`'s RNG use identical, and keep `tests/golden.py` passing the same candidate list, so the trace still replays.
- The ROADMAP figure "a move takes about 4 ms" was already stale: the original engine ran about 0.45 ms per random move, and now about 0.2 ms.
- The test suite takes about 20 s, up from 15 s, because of the golden and clone tests.

## Handoff: Phase 2
What was built:
- `view.py`:
  - `observe(state, player) -> PlayerView`.
  - `PlayerView` is a frozen dataclass with `viewer`, `state` and `sealed_bidders`, plus the helpers `me`, `pending`, `scoring_card` and `unseen_cards()`.
  - `view.state` is a private, redacted `GameState` clone. Changing it can't touch the real game. `legal_moves(view.state)` works and gives the same list as the real state for the viewer's own decision (tested).
- `determinize(view, rng) -> GameState` clones `view.state` and deals each opponent a random scoring card, drawn without replacement from the cards the viewer doesn't hold. The result passes `check_invariants()` and can go straight into `legal_moves`, `step` and `final_scores`. All are exported from `harbor_sim`.
- `Agent.choose(view, moves)`. `play_game` builds `observe(state, actor)` for each decision and never passes the real state; `moves` is still `legal_moves` of the real state. `RandomAgent` only changed its signature, so its RNG use is identical. `tests/golden.py`, `bench.py`, `test_clone.py` and `test_fuzz.py` now pass views too. The golden trace replays unchanged and was not re-recorded.

What is hidden:
- Opponents' scoring cards. In the view they are `HIDDEN_CARD == ()`. `island_value` raises `IndexError` on that card, so scoring a raw view by mistake fails loudly instead of being quietly wrong. Determinize first.
- Opponents' sealed delivery bids that are not yet revealed, in normal and runoff rounds. The engine takes the bid from cash at once and may take a loan for it, so a bid could also be read from cash, loans or loan cards. The view withdraws each sealed opponent bid completely:
  - it restores cash, loans and `supply.loan_cards`;
  - it takes the bid out of `delivery.bids`;
  - it puts the bidder back at the end of `delivery.waiting`.
  The view state is then one where those opponents haven't bid yet, which is what the search should see. The public fact of who has already bid is kept in `view.sealed_bidders`. Revealed amounts stay visible: in a runoff, everyone's tied normal-round bid is shown, and so is the viewer's own sealed bid. Once all bids are in (`ChooseDeliveryOutcome`), everything is visible.
- Bluff cards are the $0 cards that disguise a sealed bid's amount. The engine never spends them and `Player.bluff_cards` is always 2, so hiding the sealed bids hides their use. Cash, loans and everything else stay visible.
- Engine bookkeeping, with no rules change: `DeliveryAuction.sealed: dict[int, Bid]` records this round's bids until they are revealed. It is cleared in `_ask_next` when the last bid of the round arrives, and it is copied in `clone()`.

How the tests (`tests/test_view.py`) show nothing leaks. They use about 1,100 sampled states from 12 seeded games, including every state with a delivery under way.
- Indistinguishability for cards: give the opponents different cards in the real state, and the view's `repr` is identical.
- Indistinguishability for bids: from each of 18 bidding-round starts (normal and runoff), for each viewer, play the round twice with different random opponent bids and the same viewer bid. Before each bid, the two views must be `repr`-identical. The test asserts that some compared sealed bids were paid with loans.
- With no delivery, the view equals the real state with only the opponents' cards blanked, so nothing public is lost.
- Hand-built cases: a loan-funded bid is fully withdrawn; a runoff shows the tie but not the runoff bid; after the reveal, nothing is withdrawn.
- Determinized states pass `check_invariants()` and give `legal_moves` identical to the real state's, and `step` works on them. Each opponent's card is drawn from every unseen card. Mutating a view or a determinized state leaves the game unchanged. `play_game` hands each agent only a `PlayerView` for its own seat.

Measured (`python -m harbor_sim.bench`, same machine, same session; the move count of 15,607 is identical before and after):
| | before Phase 2 | after |
|---|---|---|
| clone | 29.0 us | 29.0 us |
| observe | - | 30.1 us |
| determinize | - | 33 us |
| moves/second (incl. observe) | 4,987 | 4,253–4,362 |
| games/minute | 767 | 654–671 |

`observe` costs one clone, about 13% of a random move. I kept a full copy rather than sharing unhidden parts with the real state, so that no agent can corrupt the game through its view.

Decisions:
- The view hides cards for the whole game, including after game over.
- Loan-card scarcity can't leak a sealed bid through the viewer's own legal moves. A viewer who can still borrow holds at most 1 loan, the others hold at most 8, so at least 1 loan card is always left.

Notes for Phase 3:
- The search path is `world = determinize(view, rng)`, then `legal_moves(world, pricing)` and `step(world, move)`. Each `determinize` is one clone (about 33 us), and each `step` is another clone plus apply. For one-ply search, determinize once per sample and `step` each candidate from it.
- Read your own card from `view.scoring_card` and the possible opponent cards from `view.unseen_cards()`. Don't call `final_scores` on `view.state`.
- During your own delivery bid, opponents who already bid show as still waiting, after you. A rollout from a determinized state asks them to bid again, which is how their unknown bids get sampled.
- `PlayerView.state` is a full `GameState`, so all `state.py` helpers (`opponents`, `District.contents`, ...) work on it.
- The test suite takes about 26 s.

## Handoff: Phase 3
What was built:
- `agents/heuristic.py`:
  - `HeuristicParams`: a frozen dataclass of 23 floats. `names()`, `bounds() -> (low, high)` numpy arrays, `to_vector()`, `from_vector(v)` (clips into `BOUNDS`), `with_group(group, source)` (copies one group from `source`, for ablations). `PARAM_GROUPS` maps the groups `pricing`, `bidding`, `building`, `bank_loans`, `delivery`, `valuation` to their field names; `BOUNDS` maps each field to `(low, high)`. The class docstring says what each number means.
  - `HeuristicAgent(params, seed)`: `choose(view, moves)`. Bids, reshelving, Bank placement and seizures are decided directly. Other decisions determinize the view once, prune the offered moves, `step` each survivor (about 5–15) and keep the best `value(state)`.
  - `HeuristicPricing(factory_price, harbor_price)`: every container of a district at one target price, every whole-dollar delivery bid, and Bank cash bids of minimum +0/1/2/3/5/8.
- `play.py`: an agent with a `pricing` attribute is offered `legal_moves(state, agent.pricing)`. Agents without one (RandomAgent) get the `pricing` argument as before. The golden trace still replays.
- `tournament.py`:
  - `run_tournament(lineup, players=4, games=100, seed=0, processes=None, pool=None, length="standard", max_turns=400) -> TournamentResult`. Pass an open `multiprocessing.Pool` as `pool` to reuse it across calls (Phase 4 should). `processes=1` runs inline. Call it under `if __name__ == "__main__":` on Windows.
  - `lineup` lists `Entrant(name, factory)` for seats 0, 1, ...; the last entrant fills the remaining seats. Seats rotate one place per game. Factories must be picklable top-level callables taking a seed: use `heuristic(name, params)` (a `HeuristicFactory`) and `random_entrant()`.
  - Game seed = `(seed*10 + players)*1e6 + index`; agent seed = `game_seed*10 + seat`. Results are identical for any number of processes (tested).
  - `TournamentResult.stats[name]` is an `EntrantStats` with `seats`, `win_rate`, `score` and `margin`, each an `Estimate(mean, low, high)` (95%: Wilson for win rate, normal for means). It also has `stall_rate`, `seconds_per_game`, `report()`, `summary()` (JSON-ready) and the per-game `games` list.
  - CLI: `python -m harbor_sim.tournament --lineup heuristic random --players 3 4 5 --games 120 [--seed --processes --length --max-turns --params params.json --json out.json]`.
- Tests: `tests/test_heuristic.py` checks the parameter vector and groups, that the agent only plays offered moves and never changes its view (with its own pricing and with SimplePricing), that hidden cards cannot change a choice, and that games finish and beat random play. `tests/test_tournament.py` checks the intervals, tie and stall accounting, seat rotation, and that 1 and 2 processes give identical results.

How the agent values a state (dollars, from its own seat):
- cash, plus a bonus for cash up to a small reserve;
- minus each loan at $11 plus expected interest;
- plus the exact island value under its own card (discard and two-value rules included);
- plus its cargo. Delivery proceeds are max(2 × expected top bid, own island gain − top bid). Each rival's bid is `expected_bid_fraction` × the island gain averaged over the cards it might hold, capped by its cash plus a loan. A part-full ship is credited its share of a full, varied delivery, because the most-common-colour discard makes a lone container worth nothing yet. Cargo at sea is discounted and pays a delivery cost.
- plus Bank holding containers, harbor and factory stock (a share of the asking price), extra factories and warehouses (diminishing, scaled by game left), and auctions it leads;
- with everything sliding to end-of-game leftover values in the last `endgame_horizon` of the game;
- minus `opponent_weight` × the opponents' mean rough score;
- plus a game-end term (`progress_value` + `lead_weight` × lead) × progress, plus the lead itself once the end is triggered, plus `stall_urgency` × (own turns without any production) × share of supply produced.

Decisions about the search:
- The clock (game left) for stock, capacity and loans is read before the move, unless the move ends the game. Without this, producing looked bad because it devalued everyone's stock, and games stalled.
- A move that ends the turn is stepped into the next player's turn start (interest, Bank wins). That effect is measured with EndTurn and subtracted, so acting and passing are compared fairly. Without it the agent looped TakeLoan/RepayLoan forever (free moves). A guard also stops taking and repaying a loan in the same turn.
- The lead is measured before the move, so cash is not counted twice through the lead term.
- Pruning: one layout per produce/purchase choice (the target price), the best 3 factory purchases, the best 3 cargo buys or loads, the best 2 Bank bids (all by a cheap direct estimate), at most 2 factory colours (least crowded, scarcest). Sailing to a harbor or the Bank without buying or loading is dropped.

Default parameters (and why):
| group | parameter | default |
|---|---|---|
| pricing | factory_price, harbor_price | 2, 4 |
| bidding | bid_fraction, runoff_fraction, bid_loan_margin | 0.6, 0.75, 6 |
| building | factory_value, warehouse_value | 30, 8 |
| bank_loans | loan_cost, cash_reserve, reserve_bonus, bank_win_chance, bank_container_value | 6, 2, 0.5, 0.75, 4.5 |
| delivery | expected_bid_fraction, ship_discount, delivery_cost, dock_cost | 0.75, 0.9, 1, 0.5 |
| valuation | factory_stock_share, harbor_stock_share, endgame_horizon, opponent_weight, progress_value, stall_urgency, lead_weight | 0.75, 0.7, 0.2, 0.1, 20, 8, 1 |

I started from values set by reasoning: price $2 at the factory and $4 at the harbor, so each step of the chain keeps a margin; bids at 60% of the island gain; a loan costs more than its $10. I then hand-tuned with one-at-a-time sweeps, one variant against three copies of the base, 160 games each. The tuning found:
- A first, "passive" tuning (cheaper harbors, no warehouses) beat the start point but played a degenerate, Bank-only game. It was easy to exploit.
- I kept the candidate that did well against both earlier versions and stayed healthy in self-play. It won 0.51 of 4-player games against three copies of the starting point, and 0.84 against three copies of the passive version. These figures were measured before the last fix, which reads the clock before the move.
- A last sweep around the defaults found no change outside noise, except `bank_container_value` 5.9 (win 0.33 against 0.25). Hoarding Bank containers, which score $3 each at the end, is a real edge that Phase 4 may find.
Self-play looks like a real game: building, producing, factory buying, harbor buying, deliveries with bidding, and some Bank play. 4-player games last about 78 turns (about 20 rounds).

Measured (`python -m harbor_sim.tournament`, 300 games per row, 8 processes; seconds are per game on one core while all 8 run; JSON in `runs/phase3_*.json`):
| players | heuristic vs random: win rate [95% CI] | stall | s/game | self-play stall [95% CI] | s/game | self-play mean score |
|---|---|---|---|---|---|---|
| 3 | 1.000 [0.987, 1.000] | 0.000 | 0.36 | 0.000 [0.000, 0.013] | 0.40 | 39.7 |
| 4 | 1.000 [0.987, 1.000] | 0.000 | 0.56 | 0.000 [0.000, 0.013] | 0.63 | 36.5 |
| 5 | 0.990 [0.971, 0.997] | 0.010 | 0.80 | 0.000 [0.000, 0.013] | 0.86 | 34.9 |
(Heuristic vs random is 1 heuristic against 2–4 RandomAgents. All 3 non-wins at 5 players were stalled games, which no one wins; I did not inspect them one by one.)

Known issues and notes for Phase 4:
- Tune `HeuristicParams.to_vector()` within `HeuristicParams.bounds()`, and use `with_group(group, HeuristicParams())` for the ablations.
- `factory_price` and `harbor_price` are rounded to the nearest lot price, so fitness is flat between whole dollars.
- One variant against three copies of a base is non-transitive. The "passive" tuning beat the start point but lost badly to others. Evaluate against a mix of opponents, as the roadmap plans.
- A stalled game is won by no one in the stats (scores still count). Keep `max_turns` (default 400) as the stall cut-off. Heuristic games end well before it.
- Self-play scores are low (about 35–40, below the $20 start plus island points). The default leader ends the game early, about 20 rounds at 4 players, which a stronger opponent might punish or exploit.
- The agent keeps a little memory per game: its stagnation counter and the turn of its last loan move. Make a new agent for each game, which `run_tournament` does.
- Per-game time grows with player count: about 0.4 s at 3 players and 0.85 s at 5, per core with 8 running. Making the Pool once and passing it to `run_tournament` avoids the 1–2 s Windows spawn cost per call.
- The test suite now takes about 30 s.

## Handoff: Phase 5
How to launch (from the parent folder):
- `python -m harbor_sim.gui` opens the setup dialog. In it you choose:
  - 3–5 players and the game length;
  - your seat, or "None" to spectate;
  - a bot per other seat: Heuristic (default), Evolved or Random;
  - a seed.
- `python -m harbor_sim.gui --demo [--players N --seed S --delay MS] [--auto-close] [--postscript FILE]` plays an all-heuristic game to the end on its own. Its default delay is 15 ms.
  - `--auto-close` prints the final scores and closes the window. The exit code is 1 if any Tk callback raised.
  - `--postscript` saves the table canvas at game end.
- `harbor_sim/HOW_TO_PLAY.md` is the user guide: the panels, how to make each move, and a summary of the rules as implemented.

What was built (`harbor_sim/gui/`):
- `session.py` holds the model, with no tk.
  - `GameConfig(players, length, human_seat, bots, seed, max_turns=400)` and `GameSession(config, evolved=None)`.
  - The session owns the real `state`, the `agents`, the `names` and the `log` (a list of strings). It exposes `human_to_move`, `actor`, `over`/`finished`/`stalled`, `display_state()`, `sealed_bidders()`, `status()`, `legal_moves_for_human()`, `option_text(move)`, `play(move)`, `try_play(move) -> reason | None`, `bot_step()`, `scores()`, `winners()` and `revealed_cards()`.
    - `display_state()` is `observe(state, human).state`, or the full state when spectating.
    - `play(move)` raises `IllegalMove`.
    - `revealed_cards()` only works once the game is over.
  - Every move goes through `engine.step`, so a refused move leaves the state untouched.
  - Movegen runs on the real state with `SimplePricing` for the human, and with the agent's own pricing for bots, as `play.py` does. Bots get `observe` views.
  - `load_evolved_params(runs_dir)` reads `runs/best_params.json`, or else the newest `runs/*/best_params.json`. It parses the file the way `tournament.py --params` does: `HeuristicParams(**json)`. It returns `(None, reason)` if no file is usable, and the Evolved option is then left out of the setup dialog.
  - Right now it finds `runs/evolve_main4p/best_params.json`, an intermediate file from the Phase 4 run.
- `describe.py` holds the pure text helpers:
  - `describe_move`, which never shows another player's sealed bid amount;
  - `option_text`, `describe_decision` and `reveal_text`, which logs the bids once a round closes;
  - `auction_won_text` and `turn_header`;
  - `move_group`, `group_moves` and `GROUP_ORDER`, which drive the buttons;
  - `scoring_card_rows`, `card_summary`, `score_rows` and `money`.
- `layouts.py` holds the pure editor helpers: `initial_prices`, `lots_from_prices`, `lot_entries`, `lots_from_picks`, `production_choices` (the produce sets are taken from the offered Produce moves, so there is no rules logic) and `clamp_price`.
- `board.py`: `TablePainter` draws the Bank, the supply, the delivery line and one board per player on a Canvas. The shapes are simple and original: coloured squares, labelled lot boxes, house and chimney glyphs, and a trapezoid hull. The drawing scales to the canvas width, using pixel-sized fonts so text and shapes scale together.
- `dialogs.py` holds:
  - the setup dialog and the end-of-game table, which shows every `final_scores` field, the winner(s) and every card;
  - the lot editors for Produce, Reprice, factory purchase (with harbor layout), harbor purchase (docked, or sail-and-buy), Bank bids (cash or containers; open or outbid), Reshelve and delivery bids (amount and loans). Each editor only builds the move, the engine judges it, and the editor shows the `IllegalMove` reason.
- `app.py` is the window.
  - The table sits on the left, scrollable. The side panel holds the status, delay slider, pause, new game, your card, the move buttons with their list and editors, and the log.
  - Bots move with `root.after` at the slider's delay. There is no thread, since a bot move is 10–50 ms.
  - Window size is about 1400x900 logical pixels, scaled by the screen DPI and clamped to the screen.

Tests (`tests/test_gui.py`, 10 tests, about 10 s):
- Every one of the 19 move types appears in 9 random games, and each gets a description, a group and option text.
- A heuristic bot-only session plays to the end, with winners, log and cards.
- Human moves go through the engine:
  - a legal move is logged;
  - an illegal move returns or raises the engine's reason and leaves the state unchanged;
  - nothing can be played out of turn.
- Custom layouts (split-price Produce, a bad Reprice, an unavailable factory purchase) are judged by `apply`.
- The layout helpers work as specified.
- Throughout a game with a human seat:
  - the display state never shows an opponent's card;
  - opponents' sealed bids are withdrawn from it;
  - bot bids are logged only as "places a sealed bid".
- Evolved parameters load from a missing, a broken and a valid file.
- Decision and score text read correctly.
- A Tk smoke test opens the window, opens every editor that fits, shows every move group, plays a move and runs bot ticks. It is skipped when there is no display.

The full suite has 180 tests and passed in 93 s. That run shared the CPU with the Phase 4 evolve run. The GUI tests add about 10 s to the suite.

Measured and checked:
- `--demo --auto-close` finished whole 4- and 5-player games, 96 and 85 turns, in about 20 s each, with exit code 0 and no Tk exceptions.
- I checked the layout from real screenshots at 150% DPI on a 1920x1080 screen: table, setup dialog, editors and end table.
- I also drove random human play through every editor with default inputs. Legal ones played; illegal ones showed the engine's reason (for example "cannot call the Bank this turn").

Decisions:
- When spectating, the full state is shown (all cards, and sealed bid amounts on the delivery line). The log still treats bids as sealed until the reveal.
- Opponent cards appear only in the end-of-game table, which reads the real state once the game is over.
- The move lists come from `SimplePricing`, a shortlist. The editors cover every other layout, purchase and bid.
- A Reprice to the same layout is legal in the engine and uses up an action; the GUI does not stop it.
- A game still going at turn 400 is reported as stalled (no winner), as in the tournament.

Known limitations:
- Interest payments are logged as "owes interest on n loan(s)" at turn start, without the exact amount paid. Automatic seizures, made when only one seizure option exists, are not logged on their own; the boards show them.
- No undo, no save/load, no hints from the bot.
- On small screens (720 logical pixels high), the log gets only a few lines; scroll it or enlarge the window.
- The Evolved option uses whatever `best_params.json` exists when the window opens. While Phase 4 is still running, that is its intermediate file.

## Handoff: Phase 4
What was built:
- `search/evolve.py` (`python -m harbor_sim.search.evolve`): a numpy CMA-ES over `HeuristicParams`.
  - **Normalisation.** Each field is scaled to [0, 1] within `bounds()` by `to_unit(params)` and `from_unit(vector)`. Samples are clipped to the cube, and the clipped points drive the update.
  - **`CMAES(mean, sigma, popsize)`.** Has `ask(rng)`, `tell(samples, fitness, min_sigma)`, `to_dict()` and `from_dict()`.
  - **`SearchConfig`.** Fields and defaults: players 4, length standard, popsize 14, games_per_eval 64, seed 0, sigma0 0.15, margin_weight 0.01, min_sigma 0.05, hall_of_fame_every 5, hall_of_fame_size 10, playoff_games 240, max_turns 400.
  - **Search state and the main loop.** `new_search(config)` creates a `SearchState`. `run_search(search, run_dir, hours, pool=None, max_generations=None)` runs generations, then a playoff.
  - **Checkpoints.** `save_checkpoint`/`load_checkpoint` write and read `run_dir/checkpoint.json`. It holds the config, generation, elapsed seconds, the CMA mean, sigma, covariance and paths, the hall of fame, the best candidate of the last generation, the playoff result and a per-generation history.
  - **Params files.** `save_params` and `load_params` read and write the params JSON.
  - **Each generation.** Every candidate, and the distribution mean as an extra tracked entrant, plays the same `games_per_eval` games: same seeds, same opponents in the same seats, with its own seat rotating. Each opponent seat comes from the default, the hall of fame or this generation's candidates, each equally likely.
  - **Fitness.** Win share + 0.01 × margin (clipped to ±30).
  - **Hall of fame.** Every 5 generations the current mean joins the hall of fame (the last 10 are kept).
  - **Playoff.** When the budget runs out, the default, the hall of fame and the final mean play `playoff_games` more games each. They play on new seeds against the default and the hall of fame. The winner goes to `run_dir/best_params.json`.
  - **Seeds.** Search seeds are 1e12 + seed·1e10 + generation·1e5 + game, so ordinary tournament seeds never overlap them.
  - **Randomness.** Each generation's sampling uses `np.random.default_rng([seed, generation])`, so a resumed run is identical to an uninterrupted one (tested).
  - CLI: `--players --length --hours (default 3) --games-per-eval --popsize --seed --tag --resume --playoff-games --generations --processes`.
  - **Output and resume.** Output goes to `runs/evolve_<tag>/`. `--resume` continues the checkpoint, and the checkpoint's config overrides the flags. `--hours` is the total budget over all resumes.
  - **Pool.** One `multiprocessing.Pool` is made under `if __name__ == "__main__"`.
- `search/validate.py` (`python -m harbor_sim.search.validate --params FILE --players 4 3 5 --json OUT [--games 400 --ablation-games 400 --behaviour-games 100 --seed 4000 --sections validate ablate behaviour]`):
  - head-to-head validation (1 best + rest default, 2 best + rest default, 1 default + rest best, 1 best + rest random);
  - ablations per `PARAM_GROUPS` group: reset to default vs copies of the best, and the group grafted onto the default vs copies of the default;
  - behaviour counters. `behaviour_task` replays a game like `play_game` and counts each seat's builds, production, purchases, deliveries, bids against the cargo's island value, loans from every source, Bank auctions and end state. `summarise_behaviour` turns them into means per seat-game.
- Tests in `tests/test_evolve.py` (about 7 s):
  - unit-cube round trip, with bounds always respected;
  - CMA-ES climbs a toy hill and its samples stay in the cube;
  - candidates share seeds and opponents;
  - a one-generation smoke run writes a checkpoint and `best_params.json`;
  - an exact resume round trip;
  - the params file loads as `HeuristicParams(**json)`;
  - the sleep-time guard;
  - a short behaviour run.
- The full suite has 180 tests and passed in 47 s on an idle machine.

`runs/best_params.json` format (for Phase 5): a flat JSON object with exactly the 23 `HeuristicParams` field names as keys and floats as values. Load it with `HeuristicParams(**json.load(f))` or `harbor_sim.search.evolve.load_params(path)`. It is the same format as `python -m harbor_sim.tournament --params`. Then build the bot with `HeuristicAgent(params, seed)`. The file is tuned for 4 players. The 3- and 5-player winners of the short checks are in `runs/evolve_check3p/best_params.json` and `runs/evolve_check5p/best_params.json`. They are weaker overall: the 3-player one beats the 4-player best head to head at 3 players, but does worse against the default.

Runs done (8 processes; wall-clock times):
- Smoke run, 2 generations at popsize 8 × 16 games, then `--resume` for a third: about 40 s. It confirmed the checkpoint, the resume and the playoff, and was then deleted.
- **Main run** `runs/evolve_main4p/`: 4 players, standard length. 98 generations and 94,080 games, plus the playoff, in 2.99 h of counted compute.
  - It was stopped once at generation 31 (0.85 h), on purpose. I added the `min_sigma` floor, because with noisy fitness the CMA step size was collapsing (0.15 → 0.044 by generation 30). Then I resumed it.
  - The machine then hibernated for about 9.7 h during generation 62. The run kept going after wake-up, but `perf_counter` counted the sleep, so the run ended at generation 63 and ran an interim playoff, which the gen-60 mean won. That checkpoint is kept as `checkpoint_gen63_before_sleep_fix.json`.
  - I corrected that generation's time to 100 s, added the sleep guard `counted_seconds` (a generation more than 5× slower than typical is counted as 5× typical), and resumed it to the 3-hour budget. The final playoff also chose the gen-60 mean.
  - Logs: `log_part1.txt` holds the first segment. `log.txt` holds all of it.
- Validation, ablations and behaviour at 3, 4 and 5 players: 36 min (`runs/validation_main4p.json`). The behaviour statistics were then redone with fuller loan counters: 1.6 min (`runs/behaviour_main4p.json`).
- Short searches: `evolve_check3p` (3 players, seed 3, 0.39 h, 21 generations) and `evolve_check5p` (5 players, seed 5, 0.49 h, 13 generations).
- Cross-checks of these against the default and the 4-player best: 5 min (`runs/crosscheck_3p_5p.json`). This used a throwaway script that calls `run_tournament` with the lineups listed in the report, seeds 6000 + 10·players + i.

Results (fresh seeds, 400 games each, 95% CI):
| players | best vs default: 1 best + rest default | 2 best + rest default (each best) | 1 default + rest best (the default) | 1 best + rest random |
|---|---|---|---|---|
| 3 | 0.703 [0.656, 0.745] | – | 0.206 [0.169, 0.249] | 1.000 [0.990, 1.000] |
| 4 | **0.588 [0.539, 0.635]** | 0.403 [0.369, 0.437] | 0.191 [0.156, 0.233] | 1.000 [0.990, 1.000] |
| 5 | 0.551 [0.502, 0.599] | 0.431 [0.397, 0.465] | 0.122 [0.094, 0.158] | 0.953 [0.927, 0.969] (all non-wins are stalls caused by random players) |

Ablations at 4 players: the best with a group reset, playing 3 copies of the best (fair share 0.25):
| group | win rate [95% CI] |
|---|---|
| pricing | 0.247 [0.208, 0.292] (this is a no-op: the evolved prices round to the default $2/$4, so it is the noise control) |
| bidding | 0.253 [0.212, 0.297] |
| building | 0.424 [0.376, 0.473] |
| bank_loans | 0.221 [0.183, 0.264] |
| delivery | **0.107 [0.081, 0.142]** |
| valuation | 0.233 [0.194, 0.276] |

- Delivery (`dock_cost` and `delivery_cost` raised) is the key lever. Building is frequency-dependent: building unlike the rest of the table pays.
- The evolved style:
  - one extra factory and no extra warehouse;
  - about 40% less production, with factory stock valued low and harbor stock high;
  - fuller ships (2.8 vs 2.1 containers per delivery), with twice the delivery income;
  - almost never a loan (2% of games vs 35%);
  - twice the Bank container bidding, and 4× the Bank loads;
  - games among best agents run about 60% longer (125 vs 79 turns) but finish.
- Details and lessons are in `runs/strategy_report.md`.

Decisions:
- **CMA-ES with clipping.** I used CMA-ES with clipping to the unit cube rather than a GA, and gave sigma a floor of 0.05: noisy fitness shrinks the step size otherwise.
- **The mean as a reference.** The mean is evaluated each generation as a reference, but it is not used in the update. The hall of fame stores past means rather than the noisy single best candidates. The final pick comes from a larger playoff, which cuts the winner's curse.
- **Opponents and fitness.** Opponents are drawn per seat (default / hall of fame / population, equally likely), with candidates in every seat in rotation. The margin term (0.01 per dollar) mostly breaks ties and cuts noise.
- **Rules and agent.** I made no rules or agent changes. No stall or loop bug turned up in `agents/heuristic.py`.

Known issues:
- **Plateau.** The main run plateaued around generation 40. Later means were not better against the mix, and the gen-60 mean won both playoffs. 64 games per candidate (SE ≈ 0.06) limits fine-tuning. Longer runs would need more games per evaluation or a smaller popsize.
- **Non-transitivity is real.** At 3 players the short-run winner beats the 4-player best head to head, but does worse against the default. At 5 players each beats its fair share when alone among the other kind. "Best" means best against this mix.
- **Stalls in mixed 5-player lineups.** "1 best4p + 4 check5p" stalled 4.3% of games, hitting the 400-turn cap. The GUI should keep a turn cap or a stall notice.
- **Slower games.** Best-vs-best games take longer (about 125 turns at 4 players, about 160 at 5), so they take about 1.5× the CPU per game.
- **Elapsed time.** `--hours` counts elapsed time from `perf_counter`. Machine sleep is excluded only by the 5×-typical guard.
- **Pool argument.** `play_all` uses `os.cpu_count()` for chunk sizing even when the pool is smaller. This is harmless.
- **Inferred scoring cards.** Cards D and E are still inferred. The lessons on bidding and delivery depend on island values.

## Handoff: Phase 7
What was built:
- `harbor_sim/zones.py`: every place a piece or cash can be.
  - `ZoneId(kind, owner=None, key=None)` is a NamedTuple: frozen, hashable and cheap to build. `key` is the lot price (`FACTORY_LOT`, `HARBOR_LOT`), the lot index (`BANK_LOT`, `BANK_CASH`), the `Side` of a container bid or `None` for a cash bid (`BANK_BID`), or the `Location` (`DOCK`).
  - `ZoneKind`: `SUPPLY`, `FACTORY_LOT`, `HARBOR_LOT`, `SHIP`, `ISLAND`, `BANK_LOT`, `BANK_CASH`, `BANK_HOLDING`, `BANK_BID`, `DELIVERY_BID`, `IN_HAND`, `PURSE`, `FACTORY_TRACK`, `WAREHOUSE_TRACK`, `DOCK`. `Piece`: container, cash, factory, warehouse, ship, loan card. `Role`: player, bank, supply, table.
  - `ZONE_KINDS[kind]` is a `ZoneRules` row: `accepts` (pieces), `role`, `containers` (resolver to the live Counter), `cash` (a `CashAccount` with `balance` and `credit`), `room` (free room in the capacity group; one player's lots of a side share one limit, reserve tokens included; `None` is unlimited), `leftover_value` (moved here from `components.py`: factory 0, harbor 2, ship and holding 3), `visibility` (only `DELIVERY_BID` is `OWNER`) and `stored` (`False` for `IN_HAND`, whose pieces ride on the pending decision).
  - Constructors: `SUPPLY`, `purse(p)`, `ship(p)`, `island(p)`, `lot(side, p, price=None)` (price `None` is the whole district, for capacity), `holding(p)`, `bank_lot(i)`, `bank_cash(i)`, `bank_bid(p, side=None)`, `delivery_bid(p)`, `in_hand(p)`, `dock(location, harbor_owner=None)`, `track(piece, p)`.
  - Readers: `zones_of(state)` (every zone that exists now), `container_zones(state, owner=None)` yields `(zone, counter)`, `containers_in`, `cash_in`, `room_in`, `leftover_value(kind)`, `count_containers(state, owner, kind)`.
- `harbor_sim/engine/ledger.py`: the only code that changes piece, cash, loan or token counts. Every function checks before it changes anything, so a refusal (`IllegalMove`) leaves the state untouched, and it records events when the journal is on.
  - `transfer(state, src, dst, bag)`, `transfer_all(state, src, dst)`, `arrange(state, owner, side, layout, incoming=())`, `pay(state, payer, payee, amount)`, `borrow(state, p, count=1)`, `repay(state, p)`, `build(state, p, piece, cost, color=None)`, `move_ship(state, p, location, harbor_owner=None)`, `reserve_storage` / `release_storage`, `open_auction` / `take_lead` / `close_auction`.
  - Predicates: `holds`, `has_room`, `can_afford`, `is_opponent`, `can_take_loans(state, p, count)`, `can_repay(state, p)`.
  - Journal helpers: `record(state, EventType, *fields)` (builds the event only when the journal is on), `journal_mark` and `seal_since(state, mark, p)` (makes the events since the mark private to `p`).
- `harbor_sim/events.py`: frozen events, each with a keyword-only `visible_to` (None means everyone) and `visible(viewer)`: `ContainersMoved(src, dst, bag)`, `CashPaid(payer, payee, amount)`, `Built(owner, piece, color, dst)`, `ShipMoved(owner, src, dst)`, `LoanChanged(player, change, loans)`, `StorageReserved(owner, side, tokens)`, `AuctionOpened`, `AuctionOutbid`, `AuctionWon`, `BidSealed(bidder, runoff)`, `BidsRevealed(bids, runoff)` (bids as `(bidder, amount, loans)`), `TurnStarted(player, turn)` and `GameOver`.
- `GameState.journal`: `None` by default (nothing recorded). Set `state.journal = []` to record. It is excluded from `repr` and `==`, and `clone()` never copies it, so `step`, `observe` and `determinize` give journal-free copies.
- `engine.apply_events(state, move) -> list[Event]`: the move's events, whether or not the journal is on. `apply` still returns the state, because `state = apply(state, move)` is public API (golden.py, callers); the spec's "apply returns the events" is this function.
- `PlayerView.events`: the journal events this seat may see, empty when the journal is off. The field is new, with a default, so nothing else changed.
- Rule handlers (`actions.py`, `bank.py`, `delivery.py`) keep their `require`-then-mutate shape and messages, in the same order. They mutate only through the ledger. `flow.advance` is a `STAGES` table (`Stage -> resolver`). `final_scores` reads leftovers and factory containers through `container_zones` and `leftover_value`. `check_invariants`, `containers_everywhere` and `render.py` are built on `zones_of`. `check_invariants` also checks every zone for a negative count, negative cash and over-capacity.
- Tools (standalone; they need only `setup_game`, `play_game`, `HeuristicAgent`, `HeuristicParams` and `RandomAgent`, so they also run on older versions):
  - `harbor_sim/tools/trace_games.py --root <folder holding harbor_sim> --agents heuristic|random|mixed [--params p.json] [--players 3 4 5] [--seeds a-b] [--length] [--max-turns 400] --out f.json`. It writes per game the agents, player count, length, seed, every move's `repr`, `finished`, the scores and a SHA-256 of the final state's `repr`. Agent seeds are `game_seed * 10 + seat`; `mixed` puts heuristic agents in even seats. Run it as a script, or as `PYTHONPATH=harbor_sim/tools python lowprio.py -m trace_games ...`, so that `--root` decides which `harbor_sim` is imported.
  - `harbor_sim/tools/compare_traces.py a.json b.json` prints `identical: N games, M moves`, or the first divergence per game (exit code 1).

Tests:
- `tests/data/golden_heuristic.json`, recorded on the baseline before any engine change: 5 heuristic games (3p seeds 0-1, 4p seeds 0-1, 5p seed 0; default params) and 3 mixed games (3p seed 2, 4p seed 0, 5p seed 1), 1,479 moves. Pure heuristic play never reprices or takes a plain loan, so the mixed games cover those; `test_heuristic_golden_covers_every_move_type` checks that all 19 move types occur. `test_heuristic_game_replays_identically` replays each through `trace_game` (about 8 s). `python -m harbor_sim.tests.golden` regenerates both golden files.
- `tests/test_ledger.py` (11 tests):
  - refused transfers, arrangements, payments, builds, loans and repayments leave `repr(state)` unchanged;
  - capacity counts reserve tokens and ship space; acceptance, funds and holdings predicates work;
  - for every move of 4 journaled games (mixed, random and heuristic; all 19 move types), replaying the move's events on a snapshot of the zones, cash, loans, tokens, tracks, ships and auctions gives exactly the state after the move;
  - with the journal on, the moves are identical to the traced game;
  - a view never sees sealed bid amounts: with two different sealed bids (one with a loan), the other seats' event streams are `repr`-identical, the bidder's are not, and `BidsRevealed` shows the amounts once the round closes. Throughout a random game, every count a `Bid` changes is visible only to the bidder, and no view holds another seat's private event;
  - `check_invariants` catches over-capacity, negative cash and conservation errors.
- The suite has 200 tests and passed (about 140 s on the loaded machine).

Equivalence:
- Both golden traces replay exactly: the 27 random games (moves, legal-move hashes, scores, final-state hashes; through `apply` and `step`) and the 8 heuristic and mixed games.
- `trace_games` on the baseline copy (b3626f6) against the worktree, seeds 100-133 at 3, 4 and 5 players: 102 heuristic games (18,757 moves), 102 random games (50,668 moves) and 102 mixed games (20,983 moves). All are identical: every move, the scores and the final-state hash.
- To rerun with other parameters: `trace_games.py --root <baseline> --agents heuristic --params best_params.json --seeds 100-133 --out a.json`, the same with `--root .`, then `compare_traces.py a.json b.json`.

Speed (journal off). The machine was shared with the Phase 4 search, and one process's timing drifted up to 2x within minutes (clone time on unchanged code went from 44 to 126 us). So I measured two ways:
| measurement | baseline | Phase 7 | change |
|---|---|---|---|
| `bench.py` moves/s (10 interleaved runs, 12 games each, median) | 1,091 | 1,056 | -3% |
| 4-player heuristic tournament, 16 games, `--processes 1` (5 interleaved runs, median s/game) | 0.70 | 0.72 | +3% |
| in-process A/B, 12 reps, both engines loaded in one process, random games (median; median of paired ratios) | 1,812 ms | 1,785 ms | -1.5%; paired +3.2% |
| same, one 4-player heuristic game | 603 ms | 612 ms | +1.5%; paired +7.3% |
| same, `apply` alone (replaying a heuristic game) | 315 ms | 440 ms | +40% |
| same, `step` alone (clone + apply) | 442 ms | 496 ms | +12% |
The in-process A/B (both packages imported side by side, the order shuffled each rep) is the figure to trust; the separate-process medians agree with it. Whole games are 2–7% slower, inside the 10% budget. `apply` on its own is about 40% slower, from the layer of zone lookups and from re-checking in the ledger what the handler already checked. It is a small share of a game because movegen, observe and the agent dominate. Before optimising, `apply` was 73% slower. The fixes were: messages are formatted only on refusal, each source Counter is resolved once, and the arrangement check is a plain dict balance rather than Counter arithmetic.

Design decisions:
- Placement: `zones.py` and `events.py` sit at the package top level, because every layer reads them (engine, view, render, the coming `interact/` and GUI). `ledger.py` sits in `engine/` because only rule code may mutate. `state.py` imports `zones` inside its two invariant methods, since `zones` builds on `state`.
- Identical behaviour needed identical Counters, not just identical counts: the golden final-state hash covers `repr`, and Counter key order decides the order of seizure options, which RandomAgent draws from. So:
  - `transfer` subtracts per key from the source (zeros stay, as `subtract` and `remove` left them) and adds per key to the destination, in the bag's order;
  - `transfer_all` merges with Counter `+=` (dropping colours the destination had run out of) and clears the source in place. This is exactly the old delivery to the island and the Bank-lot win.
  - Handlers pass bags in the old iteration order (for example `Lots.by_price()` for purchases and bids).
- `arrange` handles every district layout: Produce (incoming from the supply), FactoryPurchase (from the seller's lots), Reprice (nothing incoming) and Reshelve (from in hand). It rebuilds the lots as before. Its events are one decomposition: arrivals fill the lots that gain, lowest price first, then containers move from lots that lose to lots that gain. They never create a container.
- `IN_HAND` is not stored: moving into it changes nothing on the board (the handler then sets `ChooseReshelving` or `ChooseBankPlacement`, which carries the bag), and moving out of it takes nothing, since the decision is consumed. Its resolver reads `state.pending.in_hand`, so `zones_of` and the invariants still count those containers.
- Escrow is modelled as zones: a Bank cash bid is cash in `BANK_BID(bidder)`, and container bids are in `BANK_BID(bidder, side)`. Delivery bids are cash in `DELIVERY_BID(bidder)`. On AcceptBid, the winner's escrow goes to the deliverer and the same amount again comes from `SUPPLY` (the Bank's match). BuyOut pays the Bank's cash lots, which the deliverer fills one dollar at a time, as before.
- Interest is summed in the loop and paid once after it (`pay_bank_cash`), so the cash lots fill in one round-robin pass, exactly as before. `pay_bank_cash(state, payer, amount)` and `pay_bank_containers(state, source, order)` now name where the money or containers come from; `test_bank.py` was updated for that signature.
- An outbid leader's reserve tokens are now released only when the auction held containers. The old code also cleared them for a cash bid. That difference cannot be reached: a player leads at most one auction at a time, because a lead is gained on their own turn (at most one Bank call per turn) and settled at the start of their next turn.
- Sealed bids: the `Bid` handler marks the journal, borrows and pays into escrow through the ledger, then `seal_since` makes those events visible only to the bidder, and a public `BidSealed(bidder, runoff)` follows. `BidsRevealed` is recorded when the round closes, before `sealed` is cleared. `observe` filters by `visible_to`. The state-level redaction in `view.py` (withdrawing sealed bids from the view's copy) is unchanged; it edits a private copy, not the game, so it does not go through the ledger.
- `setup_game` still builds the starting state directly; the ledger governs changes, not construction.
- `District.remove` was deleted (the ledger moves per lot). `District.arrange` stays as the typed storage operation, called only by the ledger. `PlayerBoard.limit(side)` was added. `movegen` imports the loan predicates from the ledger (now indexed by player number); its output is unchanged, as the golden legal-move hashes show.
- `components.LEFTOVER_VALUE_*` moved into `ZONE_KINDS`. `agents/heuristic.py` reads them through `leftover_value` into module constants, with the same values.
- `render.py` lists lots, cargo, island, holding and in-hand containers from `container_zones`, and the Bank and supply from zone readers. The output format is unchanged, plus an "in hand" line when a decision carries containers.

Known issues:
- The GUI session plays moves with `step`, so its clones carry no journal; the GUI ignores events for now. Phase 8 should apply to the real state with the journal on (or copy the events across) when it builds the log from events.
- The ledger re-checks what handlers already checked (holdings, room, conservation), as the spec asks for refusal-safe ledger calls. That is most of `apply`'s 40%. If Phase 4-style search ever becomes `apply`-bound, the handler-side duplicates are the place to trim.
- Bank placement and seizure record one `ContainersMoved` per container, since each container may go to a different lot.

Notes for Phase 8 (interaction layer):
- Turn the journal on with `state.journal = []`, or use `apply_events(state, move)` per move. Build views with `observe(state, seat)`; `view.events` is already filtered for that seat.
- Round trip from events:
  - Drags: `ContainersMoved` gives `(src, dst, bag)` with fine-grained zones (the lot price is in `key`). `ShipMoved` gives dock to dock. `Built` gives the track.
  - Controls: `CashPaid`, `LoanChanged`, `StorageReserved` and the auction events are effects of a move, not gestures. Map them to controls, or ignore them.
  - The `arrange` decomposition above is deterministic, so a spec's `build(draft)` can read the net change per district.
  - A Sail with an anchor records `ShipMoved` and then the purchase or load transfers in the same move.
  - Delivery bids are controls. Their cash events are private to the bidder.
- `ZONE_KINDS[kind].accepts`, `role` and `room` are what `Draft.try_gesture` needs; `ledger.has_room` and `ledger.holds` work on a clone of `view.state`. The ledger functions can apply a draft's gestures to a preview clone directly: `transfer` and `arrange` work on any `GameState`.
- `IN_HAND(actor)` is the source for Reshelve and PlaceInBank gestures. Its contents are `containers_in(state, in_hand(actor))` while the decision is pending.
- `test_ledger.py` has `snapshot()` and `replay()`, which replay events on a zone snapshot. The round-trip test can reuse them.
- When rerunning the equivalence check with the Phase 4 best parameters, pass `--params` to both `trace_games` runs; the files carry the agent mix, so heuristic, random and mixed sets can sit side by side.

## Handoff: Phase 8
What was built (`harbor_sim/interact/`, headless; nothing imports tkinter):
- `pieces.py`: `PIECE_KINDS[Piece]` is a `PieceKind(sprite, by_color, fungible, draggable, count)` row. It reuses `zones.Piece`, which gained `AUCTION_TOKEN` and `BID_MARKER`; no zone accepts these two. Only containers, factories, warehouses and ships are draggable. `Token(piece, color=None, owner=None)` is one piece on the table; a ship's `owner` is its seat. Helpers: `container(c)`, `factory(c)`, `WAREHOUSE`, `ship_token(p)`, `sprite_key(token)` (for example `"container-red"` or `"ship-2"`) and `count_in(state, zone, token)`.
- `specs.py`: data plus tiny builders.
  - `Pattern(piece, src: End, dst: End, price=None, when=None, unmet="", once=False)`, where `End(kind, owner: Owner, keys=None)`. `Owner` is `ME`, `OPPONENT`, `DOCKED` (the harbor where my ship is, in the preview), `VICTIM` (the seizure's victim), `NONE` or `ANY`.
  - `MoveSpec(name, move_types, build, lead, extra, lead_controls, controls, offers)`. A spec matches a draft when every gesture fits its `lead + extra` patterns, every control set is in its `controls`, and a lead gesture or lead control is present. `build(draft) -> Move` reads the preview layouts and the draft's gestures (`layout`, `lots_from`, `bag_from`, `dealt`).
  - `SPECS` has 20 rows and covers all 19 move types.
  - `CONTROLS[name] = Control(label, kind, offered, plays, bounds, spends)`. `kind` is BUTTON, CHOICE or AMOUNT. `offered(move, view)` gives the value an offered move carries, so the options come from `legal_moves`; there is no code per dialog.
  - The controls are `end_turn`, `take_loan`, `repay_loan`, `produce` (Produce when nothing can be produced), `bank_lot` (`(LotKind, lot)` to open), `bank_cash_bid`, `bid`, `bid_loans`, `accept` and `buy_out`.
  - `DraftError(ValueError)`.
- `draft.py`: `Draft(view, decision=None)` holds the one gesture validator.
  - `check(token, src, dst, count=1) -> Verdict` is a dry run. `try_gesture(...)` is the same check, after which the gesture is applied to `preview`. `Verdict(ok, reason)` is truthy when ok.
  - `targets(token, src, count=1)` lists the zones that would accept the piece, from `drop_zones()` (the preview's zones plus my `BANK_BID` zones).
  - `control(name, value=None) -> Verdict`. A button or a lone choice needs no value.
  - `pending_controls() -> [ControlState(name, label, kind, plays, options, bounds, value)]`.
  - `compose() -> Move` raises `DraftError` with the reason: "nothing to play yet", "this does not make a whole move yet", "ambiguous: A or B", or a builder's reason such as "choose which cash lot to open" or "deal the containers evenly over the open Bank lots".
  - Also: `matching_spec()`, `cost` (cash paid in the preview plus spending amounts), `undo()`, `clear()`, and the fields `gestures`, `values`, `staged`, `preview`, `offered` and `specs`.
  - The checks, in order:
    1. it is my decision;
    2. the piece is draggable and mine, if it has an owner;
    3. src is not dst;
    4. dst accepts the piece (`ZONE_KINDS`);
    5. dst exists;
    6. src holds `count` such pieces in the preview;
    7. a pattern of an available spec matches kinds, keys, owners and `when`, and fits with the draft's earlier gestures and controls, and `once` is respected;
    8. room in the preview (`ledger.has_room`), skipped for moves within one store;
    9. `can_afford` the pattern's price.
  - A spec is available when it answers the decision (`ANSWERS`) and `legal_moves(view.state)` offers a move of its shape. The shortlist only gates which kinds of move are possible now; layouts, purchases and amounts are free.
  - The preview uses the ledger on a clone of `view.state`: `transfer`, `arrange` (shuffles within one store, which need no free room), `move_ship`, `build` and `pay` (lot prices to the seller, the $1 wage on the first Produce gesture, track costs).
  - Containers taken from `IN_HAND` shrink the preview's pending decision. For Reshelve, they shrink the bag of the destination's store, so returned containers can only go back to their own store.
  - Containers dropped on `BANK_BID(me, side)` leave my lot, and the draft holds them in `staged`, because the bid zone exists only once the auction is opened or taken over.
- `session.py`, moved from `gui/session.py` (same role and API):
  - New: `begin_draft()`, `gesture(token, src, dst, count=1) -> Verdict`, `control(name, value=None) -> Verdict` (a control with `plays` confirms at once), `confirm() -> Verdict`, `draft` and `last_events`.
  - Every move, human or bot, is `apply_events` on a clone, which then replaces `state`, as `step` did. A refusal leaves everything as it was, and the draft stays for fixing. The draft resets after every move.
  - The log is the move's headline (`describe_move`), then `describe.event_lines(events the human may see, names, state_after)`. Spectators see public events only. Bots' sealed bids are logged as "places a sealed bid" until `BidsRevealed`.
- `describe.py`, moved from `gui/describe.py`. Move phrasing is unchanged. What a move sets off is phrased from events (`event_lines`): turn headers, interest with the amount actually paid, forced loans, automatic seizures, revealed bids (with loans, and a note when a runoff follows), Bank auctions won and game over. This replaces `reveal_text` and the session's before/after state diffing, and it fixes the Phase 5 known limitation (interest without amounts, unlogged automatic seizures). A runoff reveal shows the runoff amounts, "added to the first bids".
- `gui/session.py` and `gui/describe.py` are now re-exports, so the Phase 5 window works unchanged. `--demo --auto-close` finished a 4-player game (96 turns, exit code 0).

Gesture patterns (`specs.py`; owners seen from the mover):
| spec (move) | lead gestures | may also include | controls |
|---|---|---|---|
| Build a factory | factory(colour): supply → my factory track (once; pays the next cost) | | |
| Build a warehouse | warehouse: supply → my warehouse track (once) | | |
| Produce | container: supply → my factory lot (the first pays the $1 wage to the right) | my factory lot → my factory lot | `produce` (when nothing fits) |
| Buy from a factory | container: an opponent's factory lot → my harbor lot (pays the lot price) | my harbor lot → my harbor lot | |
| Buy from a harbor | container: the docked harbor's lot → my ship (pays the lot price) | | |
| Load from the Bank | container: my holding → my ship (ship at the Bank) | | |
| Sail | ship: ocean → an opponent's harbor, the Bank, or Container Island (needs cargo); or a dock → ocean (once) | the docked-harbor purchase, the holding load (after the sail) | |
| Reprice the factory store / the harbor store | container: my lot → my lot, on the same side | | |
| Bid containers at the Bank | container: my factory lot → `BANK_BID(me, FACTORY)`; my harbor lot → `BANK_BID(me, HARBOR)` | | `bank_lot` (when opening) |
| Bid cash at the Bank | | | `bank_cash_bid`, `bank_lot` (when opening) |
| Reshelve | container: in hand → my factory lot or my harbor lot (its own store) | shuffles within either store | |
| Place in the Bank | container: in hand → a Bank container lot (dealt evenly, lowest lot first) | | |
| Seize | container: the victim's island, ship, holding, harbor lot or factory lot → a Bank container lot | | |
| Take a loan, Repay a loan, End the turn, Accept a bid, Buy the cargo out | | | `take_loan`, `repay_loan`, `end_turn`, `accept` (choice), `buy_out` (all play at once) |
| Sealed delivery bid | | | `bid` (amount), `bid_loans` |

Tests (`tests/test_interact.py`, 16 tests, about 40 s; the round trip itself takes 26 s):
- Round trip, the key test:
  - For every move of 9 games (random, heuristic and mixed at 3, 4 and 5 players), the test takes the move's own events from the real journaled state. These are the events recorded before the turn flow carries on: a scratch clone with `engine.advance` patched out gives their count, and the test checks they are a prefix of the real journal.
  - `ContainersMoved` (not into a hand), `ShipMoved` and `Built` become `try_gesture` calls from the mover's `PlayerView`, and each destination must be in `targets()`. The non-spatial parts become `control` calls.
  - `compose()` must give a move whose `step` result equals the original's: both state equality and the `snapshot` helper.
  - Result: 2,961 moves, 2,580 gestures and 1,512 controls, with all 19 move types covered.
- A larger one-off run (seeds 100-104 at 3, 4 and 5 players, for random, heuristic and mixed agents): 45 games and 12,949 moves (11,499 gestures, 6,219 controls) all round-trip, in 84 s. By move: EndTurn 2,971; Sail 2,745 (plus 233 with a harbor purchase and 179 with a load); Produce 975; Reprice 688; RaiseBankBid 622 cash and 362 containers; Bid 615; FactoryPurchase 553; TakeLoan 447; RepayLoan 380; Reshelve 362; BuildFactory 333; StartBankAuction 314 containers and 271 cash; Seize 229; BuildWarehouse 224; PlaceInBank 170; AcceptBid 155; HarborPurchase 54; LoadFromBank 45; BuyOut 22.
- Rejections, each with its reason and with the preview, gestures and staged pieces unchanged (and the zone not in `targets()`):
  - the wrong piece for a zone;
  - over capacity, in a store and on a ship;
  - an opponent's lot or harbor dock used as a destination;
  - another player's ship;
  - out of turn, for gestures, controls and compose;
  - a gesture that does not answer the decision ("you cannot produce now" while bidding);
  - mixing two moves;
  - not enough cash;
  - a second ship move.
- `targets()` agrees with `try_gesture` (then `undo`) on every drop zone, for 60 moves of a mixed game.
- Hidden information: with two different sealed bids by player 1, player 2's draft preview, `pending_controls()`, cost and event log lines are identical. Opponents' cards are `HIDDEN_CARD` in previews.
- A human plays a whole 4-player game only through `session.gesture`, `session.control` and `session.confirm`. Each move's log line matches, every bot bid is logged as "places a sealed bid", and `last_events` holds only public events or the human's own.
- The engine's reason comes back from `confirm` (producing a colour without a factory), and nothing changes.
- Compose and undo: the reasons, `undo` and `clear` restore the preview, and a staged container bid needs `bank_lot`. Log lines come from events: interest, forced loan, automatic seizure.
- The full suite has 216 tests and passed in 168 s, including `test_gui.py` (with the Tk smoke test) and both golden traces.

Decisions:
- One validator, with no per-move checks. The rules it knows are only those in the patterns and in the `ZONE_KINDS` table. Three small things depend on the move kind: returned containers go to their own store (the IN_HAND side); the anchored Sail must come first (in its builder); and the even dealing for Place in the Bank and Seize is checked at compose. Everything else (factory colours, producing the maximum, seizure order, bid minimums) is left to `apply`, and its reason comes back from `confirm`.
- The Bank lot to open is a control. `BANK_BID`'s key is the side, so a drop does not say which cash lot is wanted. Reprice is two specs, so mixing the two stores is refused when the gesture is made.
- Control amount bounds (cash, plus $10 per available loan) are hints for the UI; the engine judges.
- `describe.py` moved into `interact/` because the session builds the log, and `interact` must not depend on `gui`.

Known issues:
- `try_gesture` accepts some drafts the engine will refuse (a partial Produce, a colour without a factory, a seizure out of order). This is intended: `confirm` returns the engine's reason, and the draft stays.
- `targets()` costs one check per drop zone (about 40 to 60 zones, well under a millisecond each). Call it once per drag start, not per motion event.
- A draft is not revalidated if the state changes under it; the session drops it after every move.

Notes for Phase 9:
- `DragController`:
  - On press, hit-test a sprite to get `(token, src)`. Pass the zone the piece is in, so the ship's src is its `DOCK` zone and its token is `ship_token(me)`. Call `session.draft or session.begin_draft()`, then `draft.targets(token, src)` to light up the targets.
  - On release, hit-test the zone under the pointer and call `session.gesture(token, src, dst)`. Snap if it is ok; otherwise animate back and show `verdict.reason`.
  - Fungible pieces move one at a time, or as a stack with `count`.
  - Confirm, Undo and Clear call `session.confirm()`, `session.draft.undo()` and `session.draft.clear()`.
- Side panel: build the widgets from `draft.pending_controls()` (BUTTON, CHOICE or AMOUNT with `bounds`) and call `session.control(name, value)`. Show `draft.matching_spec().name` and `draft.cost`; `describe.option_text(draft.compose(), ...)` gives a sentence when the draft composes.
- Rendering: draw `session.draft.preview` while a draft has gestures, else `display_state()`. Also draw `draft.staged` at the Bank bid area. Animate `session.last_events`.
- The scene should map every zone that `draft.drop_zones()` can return to a screen region:
  - `SUPPLY`: trays by colour for containers and factories, plus warehouses.
  - `FACTORY_LOT(owner, price)` and `HARBOR_LOT(owner, price)`: one slot per price on that owner's board.
  - `FACTORY_TRACK(owner)` and `WAREHOUSE_TRACK(owner)`: the track slots.
  - `SHIP(owner)`: the cargo area on the ship sprite. The ship sprite itself sits in a `DOCK` zone.
  - `DOCK(OCEAN)`, `DOCK(CONTAINER_ISLAND)`, `DOCK(BANK)` and `DOCK(HARBOR, owner)`: ship berths.
  - `ISLAND(owner)`: an area on the offshore island photo.
  - `BANK_LOT(i)` and `BANK_CASH(i)`: the Bank lots.
  - `BANK_HOLDING(owner)`: the holding areas.
  - `BANK_BID(owner, side)`: the leader's bid on the auctioned cash lot. For a new bid, place it next to the cash lots and use `bank_lot` to pick the lot.
  - `IN_HAND(owner)`: a tray shown only while a Reshelve or Place-in-Bank decision is pending.
  - `PURSE` and `DELIVERY_BID`: text overlays, not drop targets.
  - Hit-testing needs only the zone at a point; the draft decides what is allowed.
- Sprites come from `sprite_key(token)`. `PIECE_KINDS[...].draggable` says which sprites respond to a press.

## Handoff: Phase 9
How to launch is unchanged: `python -m harbor_sim.gui` (setup dialog), or `python -m harbor_sim.gui --demo [--players N --seed S --delay MS] [--auto-close] [--postscript FILE]`. `HOW_TO_PLAY.md` now describes the photo table and drag-and-drop play.

What was built (`harbor_sim/gui/`):
- `tools/prepare_assets.py` (Pillow, build time only): `python -m harbor_sim.gui.tools.prepare_assets --zip "<path>/Container Game Photos.zip"`. The default zip path is the folder above `harbor_sim/`. It reads the nested zips (skipping `__MACOSX`), trims each photo to its alpha box, and writes every size the scene draws (`scene.asset_requests()`) at each display scale in `assets_index.SCALES` (0.6, 0.7, 0.8, 0.9, 1.05). Output: `assets/s<percent>/<asset>[-r]-<w>x<h>.png`, where w x h is the size in table units and `-r` marks a quarter turn. It wrote 445 PNGs, 15.1 MB.
- `assets_index.py`: `ASSETS_DIR`, `SCALES`, `asset_file()` and `best_scale(fit)`. Nothing else in the GUI knows file names.
- `scene.py`: pure data and geometry, with no tkinter.
  - `SCENE[(ZoneKind, key)] -> Region(surface, rect, slots, scale, inner, rotate, stacked, label, layer)`.
    - `surface` is the photo the rect is on: the owner's `BOARD`, the `OFFSHORE` or `CONTAINER_ISLAND` photo, the owner's `SHIP`, or the `TABLE`.
    - `rect` is in 0..1 coordinates of that photo.
    - The key is the zone's key (lot price, `Location`, Bank lot index, bid side), or the owner's `PlayerColor` for `ISLAND` and `BANK_HOLDING` (`KEYED_BY_OWNER_COLOR`). A row keyed `None` serves every key.
    - A new location is one row.
  - `SlotLayout(cols, fixed, gap).place(n, size, rect)` gives the snap positions:
    - `fixed` cuts the rect into printed cells (the tracks, the supply);
    - otherwise pieces are packed from the top and squeezed together, overlapping, so any count stays inside the rect.
  - `TableScene(players, focus)` arranges a 1600 x 1000 table in "table units":
    - the focus board (the human's, or seat 0 when spectating) is large at the bottom left;
    - the other boards sit in the top row in turn order, with the open sea and the supply under them;
    - the Off-Shore Bank island and Container Island are to the right of the large board, with their docks underneath;
    - the Bank bid trays and the in-hand tray are under the large board.
  - API:
    - `layout(state, draft=None, sealed_bidders=()) -> list[Sprite]`;
    - `zone_rects(state) -> [(zone, rect, layer)]`;
    - `zones_at(x, y, state)` (topmost first; among equal layers the focus seat's zone comes first) and `zone_at(x, y, state)`;
    - `region_of(zone, state)` and `asset_requests()`.
  - `Sprite(x, y, w, h, layer, asset, rotate, token, zone, text, font, frame, style, carrier)` is one image, label or frame. `carrier` is the ship a cargo container rides on.
  - Pieces come from `PIECE_KINDS` and `count_in`. Zones that share one rect (every player's `BANK_BID(p, side)` tray) share its slots. `draft.staged` is drawn in the bid trays.
- `renderer.py`:
  - `ImageBank` loads a scale's PNGs once each.
  - `Renderer.fit(w, h)` picks the largest prepared scale that fits the canvas.
  - `Renderer.draw(sprites, banner)` keeps the canvas items per sprite.
  - Also: `draw_sprite`, `highlight(rects)`, `clear_highlight`, and `sprite_at(x, y)` (the topmost draggable piece).
- `drag.py`: the one `DragController(renderer, host)`.
  - Press: it hit-tests a sprite, takes `session.draft or session.begin_draft()`, highlights `draft.targets(token, src)` once, and lifts the piece with anything it carries. A ship lifts its cargo; a supply stack stays and one piece comes off it.
  - Motion: the piece follows the pointer.
  - Release: it takes the first zone under the pointer that is a target, else the topmost zone, and calls `session.gesture(token, src, dst)`. On ok, the table is redrawn from the preview, so the piece snaps into its slot. Otherwise the piece glides back and the reason is shown.
- `animate.py`:
  - `plan(events, before, after, skip) -> [Tween]` is pure. It matches `ContainersMoved`, `Built` and `ShipMoved` to sprites, and a ship carries its cargo sprites. `CashPaid` becomes a flying banknote.
  - `Animator` plays tweens with `after()`, and also has `glide`, `finish` and `forget`.
  - Bot moves animate within 80% of the bot delay (at most 600 ms); a delay of 0 is instant.
  - After the human's Confirm, the pieces already dragged by hand are skipped (`skip` = the draft's (src, dst) pairs), and the side effects still animate.
- `app.py`:
  - The table canvas sits on the left and the side panel on the right.
  - The side panel holds:
    - the decision, seed, turn, loan cards and auction tokens;
    - the bot delay and Pause;
    - New game;
    - the scoring card, drawn with container photos;
    - "Your move": `matching_spec().name`, `cost` and the `option_text` of `compose()` or its reason, Confirm, Undo and Clear, and one widget per `draft.pending_controls()` row (BUTTON, CHOICE as a grid of option buttons, AMOUNT as a spinbox plus Set);
    - the log.
  - `main()` makes the process DPI-aware on Windows (`SetProcessDpiAwareness(1)`), so a 150% screen gets real pixels (1920x1080) instead of a blurred 1280x720.
- `dialogs.py` keeps only `SetupDialog` (players, length, seat, bots including Evolved, seed) and `EndDialog`, which is now centred over the window.

Deleted:
- `gui/board.py` (`TablePainter`, `draw_card`, the colour tables);
- `gui/layouts.py` (the editor helpers);
- the seven `EditorDialog` subclasses with `PriceRows`/`PickRows`/`swatch` in `dialogs.py`;
- the `gui/session.py` and `gui/describe.py` re-exports. Nothing imported them except `test_gui.py`, which now imports `interact`.

How zones map to the photos:
- On a board:
  - lots: harbor lots $6 to $2 across the middle; factory lots $4 to $1 along the bottom, right of each lot's price label and machine;
  - tracks: the factory track is the left column and the warehouse track the right column;
  - `DOCK(HARBOR, owner)`: the quay band along the top edge, where ships lie horizontally in a 2x2 grid;
  - overlays: `PURSE` is the name plate on the logo, and `DELIVERY_BID` sits under it.
- `BANK_LOT` I to III are the three squares at the top of the Off-Shore island, and `BANK_CASH` are the three round $ markers at its foot.
- `BANK_HOLDING(p)` is p's colour hexagon on the Off-Shore island, and `ISLAND(p)` is p's colour hexagon on Container Island. The brief said the offshore hexes hold the island containers; but Container Island has its own five player-colour hexes, and the Bank holding also needs a place per player. So deliveries go to Container Island and Bank winnings to the Off-Shore Bank. Swapping is two rows' `surface`.
- `SHIP(p)`: the whole ship sprite is the drop target, and the cargo sits one container per bay of the hold, turned a quarter.
- Docks:
  - `DOCK(OCEAN)` is the "Open sea" strip;
  - `DOCK(BANK)` and `DOCK(CONTAINER_ISLAND)` are strips under each island.
  The photos' own docks (the notches at the island foot, the long pier) are too small for horizontal ship photos, and no rotated ship assets are made.
- `SUPPLY`: 11 trays (containers and factories by colour, warehouses), each with its count. `IN_HAND`: a tray shown only while the zone exists.
- `BANK_BID(p, FACTORY|HARBOR)`: two trays under the large board. `BANK_BID(p, None)` (a cash bid) is drawn as the line "Teal bids $5" beside its lot, together with the auction token.
- Hidden information: everything is drawn from `session.display_state()` (the human's `PlayerView`) or the draft's preview, which is made from it.
  - Sealed bidders get the bid-marker photo, from `session.sealed_bidders()`.
  - A bid amount is shown only for a bidder who is no longer waiting. In a view, a sealed opponent bid is withdrawn and its bidder is put back in `waiting`. So the viewer sees only their own sealed bid and the revealed ones.

Photo colour mapping: engine `BLUE` uses the `blue_gray` photos; player colours map to boards and ships by name. Unused photos: the white angled container, the two tiles, the $0/$2/$5/$20 bills and the scale reference JPEGs.

Tests:
- `tests/test_scene.py` (11 tests, headless except one):
  - every `asset_requests()` entry exists at every scale with the right pixel size, and the folder is under 40 MB;
  - every request loads as a `PhotoImage` through `ImageBank` (skipped without a display);
  - every zone that `Draft(view).drop_zones()` returns, in sampled random games at 3, 4 and 5 players and for every seat as the human, has a region and a rect; all zone kinds except `DELIVERY_BID` are seen;
  - layouts of sampled states draw only prepared assets, inside the table;
  - the focus board is the largest and boards don't overlap;
  - `SlotLayout` keeps pieces inside the rect (the centre only, when a printed cell is smaller than the piece);
  - at the maximum counts the setup allows, every piece's centre is inside its zone's rect, and the whole piece is too wherever it fits. The test state is extended length, and every store is full: 8 in one factory lot, 5 in one harbor lot, 5 on the ship, every container of every colour on each island and in each holding, 4 factories, 5 warehouses, and every ship at the Bank;
  - `zone_at(centre of each rect)` returns the zone itself, or a region drawn above it, or a tray it shares; lots and islands always return themselves;
  - `SCENE` keys are unique;
  - a sealed bid shows as a marker and never as an amount to another seat;
  - tweens end on their sprites, and hand-made moves are skipped.
- `tests/test_gui.py`:
  - The session and describe tests from Phase 5 are kept, now importing `interact`. The custom-layout test builds `Lots` directly. The layout-helper and editor smoke tests were removed with their code.
  - `test_scripted_drags_play_moves_through_the_engine` uses synthetic press, motion and release events on the real `DragController` of a real `HarborApp`. It runs these moves, each confirmed through the engine and checked in the log and state:
    - a Produce (supply → own $3 factory lot);
    - a refused drop (onto another player's lot), which returns with a reason;
    - a factory purchase (an opponent's factory lot → own $4 harbor lot);
    - a sail with an anchor (ship → player 1's harbor dock, then that harbor's lot → own ship);
    - a delivery bid through the generated amount control.
  - `test_window_plays_bots_with_animation` checks that 25 bot moves with animation raise no Tk errors and load no missing images.
- Full suite: 227 passed in 90 s.

Measured and checked:
- `--demo --auto-close`:
  - a 4-player game, seed 7: 100 turns, 261 moves, about 25 s, exit code 0;
  - a 5-player game, seed 2, with `--postscript`: 72 turns, exit code 0, and the PostScript includes the photos.
- The layout was checked on real screenshots at 1900x961 physical pixels (display scale 0.9): early, mid and end of 3-, 4- and 5-player games, and a human mid-drag (a container from the supply with the factory lots outlined; the ship with all docks outlined).

Decisions:
- Assets are pre-scaled per display scale, because `PhotoImage` only zooms by whole numbers. The window picks the largest prepared scale that fits, and scrolls when even 0.6 doesn't fit.
- PNGs are read in Python and handed to Tk as base64 `data`. Under pytest's output capture, `PhotoImage(file=...)` sometimes failed with an empty `TclError`, apparently in Tcl's file channels.
- Ships are always horizontal. A docked ship is drawn at the scale of the board or strip it lies on, so it changes size when it sails.
- One piece moves per drag (`count=1`). Moving a stack means several drags.

Known issues:
- Region rectangles were measured by eye on the teal board. The purple and pink boards use simpler art with the same layout, and the pieces land inside their frames.
- Some board photos have a strong shadow (teal, black), which is in the photos.
- With 3 or 4 players, the top row leaves empty table on the right.
- Opponents' boards are drawn at about half size, so containers there are about 20 px wide at scale 0.9. They are readable but small.
- Several ships at one dock overlap their captions. Five ships at the Bank squeeze into three overlapping rows.
- There is no keyboard alternative to dragging, and no hover tooltips.
- Undo and Clear redraw the table without animation.

## Handoff: Phase 10
What was built (`harbor_sim/interact/`, headless; the engine is unchanged):
- `flows.py`: guided actions as data, run by one engine.
  - Steps:
    - `Auto(label, effect)`: the flow does it in the preview, for example the wage and production.
    - `Choose(field, label, value, options=None, text, zones, drag, picks, effect, default, when)`: one pick.
      - The options are `value(move, run)` over the offered moves (`legal_moves` with SimplePricing) that agree with the earlier choices. `options(run)` is used instead only where a shortlist is too narrow, and then it gives the engine's own range: cash bids at the Bank (minimum to cash) and delivery bids (0 to cash plus $10 per loan still open).
      - A Choose with a single option fills itself in.
      - `zones(run, value)` are the board places of an option (for `at_zone`). `drag` patterns and `picks(run, token, dst)` let a dropped piece pick an option (the ship's dock, a factory or warehouse on a track, the auction token on a Bank lot).
    - `Place(field, label, patterns, fill, minimum, limit, when)`: containers move only as the step's patterns allow. `patterns` may be a function of the run (Reprice by side; Seize and Place in Bank narrow theirs, see below).
      - "Done" calls `fill`, which puts what is left in a tray at the price SimplePricing gives its colour, choosing the layout that moves the fewest stored containers.
      - It then refuses while a source tray still holds containers, or fewer than `minimum` have moved. A minimum can be a function, such as the size a container bid must reach.
  - `ActionFlow(name, action, offers, steps, build)`. `FLOWS` is the table and `FLOW[name]` looks one up. `CardAction` names the card's panels, the free actions and the answers.
  - `FlowRun(flow, view, prefill=(), offered=None)` runs one flow for one seat:
    - `step`, `complete`, `options()`, `patterns()`, `choices`, `preview`, `staged` (tray contents for drawing) and `moves()`;
    - `choose(v)`, `place(token, src, dst, count=1)` (a Place gesture, or a drop that picks an option), `done()`, `back()` (replays the history without its last entry), `targets(token, src)`, `compose()`, `check()` (`step` on a scratch copy of the view) and `describe_step()`.
    - A drag of the piece of a choice that filled itself in confirms it. For example, dragging the token onto the only lot you can outbid, or a docked ship to the ocean.
- `specs.py` now holds only `Pattern`/`End`/`Owner` (plus `Owner.SELLER`, the chosen seller), the pattern constants, `tray(player, key)` and the builders (`layout`, `lots_from`, `bag_from`, `dealt`, `seized`) and `FlowError`. `MoveSpec`, `SPECS`, `CONTROLS` and `ControlKind` are gone.
  - Trays are `IN_HAND(me, key)` zones:
    - `Side.FACTORY`: new or returned containers for factory prices;
    - `Side.HARBOR`: bought or returned containers for harbor prices;
    - `BOUGHT`: picked from a seller;
    - `None`: containers to place in the Bank.

    `BANK_BID(me, side)` is a tray until the bid is played.
  - New pattern rows:
    - `TRAY_TO_FACTORY`, `TRAY_TO_HARBOR`, `PICK_FROM_FACTORY` (from the seller's lots into the bought tray, priced);
    - `TOKEN_TO_LOT`: the auction token from the supply onto `BANK_LOT` or `BANK_CASH`. It is configuration, not code, and the `bank_lot` control is gone.
- `draft.py` is the step validator. `Draft(view, chosen)` holds `preview`, `trays`, `gestures` and `cost`.
  - Methods:
    - `fit(patterns, token, src, dst)`;
    - `check` and `try_gesture(token, src, dst, count, patterns)`;
    - `targets(token, src, patterns)`;
    - `drop_zones(patterns)`;
    - `held(zone)`;
    - `fill_tray(src, tray, bag)`, for Auto steps.
  - The checks are those of Phase 8, against the step's patterns instead of the specs.
  - Moves into a tray take from the board through the ledger (into `IN_HAND`), and moves out of a tray land through the ledger, so capacity is still the ledger's.
  - Free-form drafting (any drag starting any move) is removed.
- `catalog.py`: `ActionCatalog(view, decision=None, turn=None, flow=None)` is the single source of what can be done now.
  - `by_action() -> {CardAction: Availability(available, reason)}` covers the 8 action panels (the 7 card actions plus "Load from holding", the Off-Shore Bank anchor box) and Request loan, Repay loan and End turn.
    - Reasons are checked in order: "the game is over", "confirm or undo first", "not your turn", "answer the current decision first", "no actions left", then a per-action `REASONS` table ("once per turn", "can't afford", "can't afford the $1 wage", "your ship is not docked at an opponent's harbor", "nothing to reprice"...).
    - Loans use the engine's predicates (`can_take_loans`, `can_repay`), so a loan stays available after 2 actions, as the engine allows.
  - `entries() -> [Entry]`: the flows that can start, then the free moves. `Entry(action, label, flow, prefill, move, current)`.
  - `at_zone(zone)`:
    - the options of a flow's first choice whose `zones` include the zone, including choices that filled themselves in;
    - or the flow, when its first step is a Place whose patterns touch the zone;
    - and the running flow, for its trays and targets.
  - `for_drag(token, src)`: the running flow if its step takes the drag, flows whose first step takes it, and `at_zone(src)` entries with a prefill whose next step takes it (a container in an opponent's factory lot gives a Factory Purchase from that seller).
  - `targets(token, src)` and `run(entry) -> FlowRun`.
- `turn.py`: `TurnTransaction.begin(state, player)` keeps `checkpoint` and `applied: [Applied(move, before, after, events, note)]`.
  - `state`, `open`, `moves()`, `apply(move, note)` (on a clone; it raises IllegalMove and changes nothing) and `undo()` (pops; the earlier state object is untouched, so the restore is exact).
  - `pending_commit` is the first matching `COMMIT_POINTS` row for the latest move:
    - "the game ends";
    - "you end your turn";
    - "your delivery starts an auction and ends your turn";
    - "your outbid sends the other player's containers back to reshelve";
    - "your actions are used up: the turn ends";
    - a catch-all, "another player must decide".
- `session.py`:
  - `committed` is the real state the bots see. `state` is the committed state plus the open turn (its setter replaces the game and drops the turn and flow).
  - `turn`, `flow`, `catalog()`, `start_flow(entry)` (a free-move entry plays at once; End turn calls `request_end_turn`), `flow_step(op, *args)` with ops `choose`, `place`, `done`, `back` and `cancel`.
  - `drag_targets(token, src)`, `drop(token, src, dst, count=1)` (advances the running flow, or starts the flow the drag fits), `undo()` (cancels the running flow, else takes back the latest move and its log lines and counters).
  - `request_end_turn()`, `pending_commit`, `turn_moves()`, `confirm_commit()`, `bots_may_act` and `display_state()` (the human's view, uncommitted actions included).
  - A finished flow is checked with `step`. If the engine refuses, the flow steps back to its last step and the reason is returned.
  - Moves answering `ChooseAction` go into the transaction. Answers (bids, accept or buy out, reshelve, place in Bank, seize) are committed at once.
  - `bot_step()` raises `RuntimeError` while a turn is open or awaiting its commit, and plays on `committed` through `observe`.
  - `play(move)` and `try_play(move)` remain for scripts and tests: they apply through the transaction and confirm any commit point reached.
  - The log gets the provisional actions too; undo removes their lines.
- GUI, adapted only as far as needed:
  - `app.py`: the "Your move" panel shows one of three things:
    - the catalog's entries as buttons (with Undo when a turn is open);
    - the running flow's step: option buttons, a spinbox for a range, Done, Back and Cancel;
    - the confirmation, listing the turn's moves, with Confirm and Undo.

    The bot tick waits on `bots_may_act`. The log is redrawn when undo shortens it.
  - `drag.py`: press uses `session.drag_targets` and release uses `session.drop`.
  - `scene.py`: `layout` draws a flow's trays (`draft=session.flow`), and `zone_rects`, `zones_at` and `zone_at` take `extra` zones (trays) for hit-testing.
  - `pieces.py`: the auction token is draggable; its sprite key is `auction-token`.

The flows table (`flows.FLOWS`):
| flow (card action) | steps |
|---|---|
| Build | Choose what to build (a colour you can build, or a warehouse; by dragging the piece onto your track) |
| Produce | Choose which factories produce (only when the room forces a choice) → Auto: pay $1 to the right, produce one container per factory into the "new" tray → Place: tray → your factory lots, and shuffles among them; "Done" fills the defaults |
| Factory Purchase | Choose the seller → Place: pick from their factory lots into the bought tray (priced; at least 1, at most your harbor room) → Auto: to your harbor tray → Place: harbor tray → your harbor lots, and shuffles |
| Harbor Purchase (docked) | Place: the docked harbor's lots → your ship (at least 1) |
| Load from holding (at the Bank) | Place: your holding → your ship (at least 1) |
| Sail | Choose the dock (by dragging the ship) → Place, optional: buy onto the ship (to a harbor) or load from the holding (to the Bank), only when such an anchor is offered |
| Reprice | Choose the store → Place: shuffles within that store |
| Call Bank | Choose the lot (by dragging the auction token onto a Bank lot: open it, or outbid on it) → Choose the cash amount (container lot), or Place: your lots → your Bank bid (cash lot; at least the size that outbids) |
| Delivery bid | Choose the amount → Choose the loans ("Done" takes the fewest needed) |
| Accept or buy out | Choose the outcome |
| Reshelve | Auto: the returned containers go into the factory and harbor trays → Place: each tray → its own store's lots, and shuffles |
| Place in Bank | Auto: the containers won go into the hand tray → Place: dealt onto the next open lot, one at a time ("Done" deals the first offered order) |
| Seize | Place: from the first of the victim's places that still holds containers (island, ship, holding, harbor, factory) onto the next open lot, exactly the count ("Done" takes the first offered seizure) |
Free moves (Take loan, Repay loan, End turn) are catalog entries, not flows.

Tests (`tests/test_interact.py`, 16 tests, about 27 s):
- Round trip, the key test:
  - Every move of 9 games (random, heuristic and mixed agents at 3, 4 and 5 players) is made from the mover's view through `ActionCatalog.entries()` and its FlowRun:
    - choices by dragging where the step has drag patterns (the ship, factories and warehouses, the auction token), otherwise by `choose`;
    - placements solved toward the move's own effect (the move applied with `engine.advance` patched out), one gesture at a time, each checked against `targets()`.
  - The composed move's `step` result must equal the original's, by state equality and by the ledger `snapshot` helper. All 19 move types are covered.
  - Result: 2,961 moves: 2,184 through flows and 777 free moves; 669 drags, 861 choices, 1,933 placements.
  - By flow: Sail 666, Call Bank 438, Delivery bid 228, Produce 224, Reprice 139, Factory Purchase 125, Build 111, Reshelve 88, Accept or buy out 59, Seize 47, Place in Bank 34, Harbor Purchase 15, Load from holding 10.
  - A 45-game one-off run: seeds 100-104 at 3, 4 and 5 players, for random, heuristic and mixed agents: 45 games and 11,908 moves (8,603 through flows and 3,305 free moves; 2,691 drags, 2,941 choices, 8,077 placements), all 19 move types, all identical, in 79 s.
- Produce:
  - the containers are made automatically, one per factory, into the tray, and the wage is paid to the right;
  - drops onto a harbor lot, an opponent's lot, the ship, a Bank lot or a Bank bid are refused and are not targets;
  - so are a drop straight from the supply, a colour that was not made, and more than the tray holds;
  - stored containers may be repriced within the factory store, and "Done" places the rest;
  - "Done" with no drags is valid at 3, 4 and 5 players;
  - when room forces a choice of colours, only the engine's combinations are offered.
- Catalog: every `at_zone` entry for every zone, and every `for_drag` entry of every piece (containers, ships, factories and warehouses in the supply, the auction token) dropped on each of its targets, is finished with defaults in sampled mixed games at 3, 4 and 5 players. Every finished move is accepted by `step` (1,117 at_zone and 1,435 for_drag completions).
- The auction token chooses the Bank lot, for a cash or a container bid. `by_action` reasons are checked: not your turn, can't afford, the $1 wage, once per turn (Produce, Call Bank), no actions left (while a loan can still be repaid), and answer the current decision first.
- Undo: Produce, a loan and a Factory Purchase, then undo twice gives the state after Produce exactly, and once more gives the checkpoint exactly. Both are checked by `==` and `snapshot`, and the log and move count come back too.
- Bots: `bot_step` raises while the turn is open and while it awaits confirmation; every card action then says "confirm or undo first". Confirming lets the bots act.
- Commit points: End turn (and undoing it), the 2-action end, a delivery sail (by dropping the ship on Container Island), and a Bank outbid with a container bid. The too-small bid is refused by the step minimum; the bid that outbids leaves player 0 to reshelve. Confirming lets the bots act, and the next bot move is played.
- Answers commit at once (a delivery bid).
- Hidden information: with two different sealed bids by player 1, player 2's flow preview, options, `by_action` and log lines are identical, and opponents' cards are hidden in previews.
- A human plays three whole games (4p, 3p and 5p) only through `start_flow` and `flow_step`, confirming at commit points. Log lines match, bot bids are logged as sealed, and the human's events are public or their own.
- `test_gui.py`: the scripted drag test is rewritten for flows:
  - Produce from the panel, then a drag from the tray to the $3 lot, then Done;
  - a refused drop;
  - a Factory Purchase by dragging into the bought tray, Done, then from the harbor tray to the $4 lot, Done, then Confirm;
  - Sail with an anchor;
  - a delivery bid through the amount spinbox.
- The full suite has 227 tests and passed in 74 s, including both golden traces and the hidden-information tests. `python -m harbor_sim.gui --demo --auto-close --players 4 --seed 7` finished (100 turns, 261 moves, exit code 0).

Decisions:
- One flow engine and one table. The rule knowledge in the flows is only what decides which pieces may move where:
  - Produce makes exactly the forced containers;
  - the seizure order (the first non-empty place, from the order of the `SEIZE` patterns);
  - the Bank deals onto the next open lot (`_dealing` narrows the step's patterns to that lot);
  - a container bid's minimum size.

  Everything else (colours, prices, amounts, minimum bids) comes from `legal_moves` or the engine's range, and `step` judges the composed move.
- Pick steps pay as they pick, as in Phase 8, so `cost` shows the running total.
- Cash amounts are ranges (`range` objects), not the 4-value SimplePricing shortlist, so every engine-legal amount is reachable.
- A turn begins at the human's first move answering `ChooseAction`. That equals the state at the start of their actions, since nothing else happens in between. If everything is undone, the turn is dropped.
- Answers outside the turn's actions commit at once, even when they happen on the human's own turn (Place in Bank at the start of the turn, Accept or buy out). The spec lists them as answers, and they need no confirmation.
- `play()` stays as a script API that auto-confirms, so the older session tests and tools keep working.
- `by_action` includes "Load from holding" as its own panel (the Off-Shore Bank anchor box on the card), because a ship already at the Bank loads as a standalone action.

Known issues:
- The `at_zone` and `for_drag` scratch runs clone the view once per flow per call. Build the catalog once per hover or press, not per motion event.
- A refused "Done" replays the flow's history (cheap, but it rebuilds the preview).
- The GUI is minimal on purpose:
  - no card;
  - no board-click popups;
  - no token sprite to drag: the catalog and session accept the token drag, but the scene draws no draggable token yet;
  - no confirm dialog: the confirmation is a panel row;
  - trays are drawn in the shared "In hand" region under the large board.
- `HOW_TO_PLAY.md` still describes the Phase 9 drafts (Confirm per move). Phase 12 updates it.

Notes for Phase 11 (table):
- Draw from `session.flow.preview` while a flow runs, else `display_state()`. Pass `draft=session.flow` to `layout` for the trays.
- Give the trays real regions:
  - `IN_HAND(me, Side.FACTORY)` ("new containers") beside the factory lots;
  - `IN_HAND(me, Side.HARBOR)` beside the harbor lots;
  - `IN_HAND(me, "bought")` near the seller's board;
  - `IN_HAND(me, None)` for containers to place in the Bank;
  - `BANK_BID(me, side)` at the Bank.

  `zone_rects` and `zones_at` already take `extra` zones; pass `drag.targets` or the flow's `staged` keys.
- Auction token drop zones are `BANK_LOT(i)` and `BANK_CASH(i)`; the token's source is `SUPPLY` (the tokens resting by the Bank). Draw `bank.auction_tokens` tokens there with `Token(Piece.AUCTION_TOKEN)` (sprite `auction-token`).
- Ship drags: the source is the ship's `DOCK`; targets come from the Sail flow's options.

Notes for Phase 12 (input):
- Card: `catalog.by_action()` gives dimming and reasons per `CardAction`. Clicking a panel starts `catalog.entries()` for that action. Highlight the board places with `run.targets(...)` or the option zones (`step.zones(run, value)` for each of `run.options()`).
- Board click: `session.catalog().at_zone(zone)`. One entry starts at once; several make a popup of `entry.label`. Then `session.start_flow(entry)`.
- Drag: press uses `session.drag_targets(token, src)`, and release uses `session.drop(token, src, dst)`, which starts the right flow (with the prefill the source implies) or advances the running one.
- Side panel: `session.flow.describe_step()`, the options (`step.text(run, v)`; a `range` means a spinbox), Done (`flow_step("done")`), Back, Cancel, Undo (`session.undo()`) and End turn (`session.request_end_turn()`).
- Confirm dialog: when `session.pending_commit` is set, list `session.turn_moves()` (with `describe.option_text`). Confirm calls `session.confirm_commit()`, then schedule the bots. Back or Undo calls `session.undo()`.
- The three-ways test can drive one turn through `start_flow` (card), `at_zone` entries (board) and `drop` (drags), and compare `session.state`.

## Handoff: Phase 11
The table now follows the real one: the two islands in the middle, every board in front of its player facing the centre, ships that turn as they sail and dock nose-in, and the player-aid card under the focus player's board. The engine and `interact/` are unchanged. Interaction semantics are Phase 10's: a drop still resolves to the same zone (`DOCK`, `BANK_LOT`, trays...).

What was built (`harbor_sim/gui/`):
- `scene.py`, pure geometry and data:
  - `Placement(x, y, rotation, scale)`: a surface's centre in table units, its clockwise rotation in degrees, and its scale against `SURFACE_SIZES` (the photos' proportions at "physical" scale 1: board 760x465, islands 500x653, ship 230x56).
  - `transform(placement, size, local)` and `inverse(placement, size, point)` map 0..1 surface coordinates to table units and back. `Mount(placement, size)` wraps them in "surface units" (the surface's own unturned frame at its scale). It offers `point`, `local` (the inverse), `units(rect01)`, `quad(rect)` and `outline()`.
  - `Quad`: a turned rectangle (4 corners) with `center`, `bbox` and `contains`. `box(cx, cy, w, h, angle)` builds one.
  - Regions stay in surface-local 0..1 coordinates; the old rows are unchanged. Slots are computed in surface units and then transformed. `zones_at`/`zone_at` take the point into each surface's frame through `Mount.local`, so a hit-test is a plain rect test. `zone_rects(state, extra)` now returns `(zone, Quad, layer)` for outlines.
  - `Sprite` has `angle` (clockwise degrees; images are prepared per angle) instead of `rotate`, `quad`/`rect` (bbox), `image_key = (asset, w, h, angle)` with w x h the unturned size, and `approach` (a docked ship's approach point). Text sprites are always upright: plates, counts and labels sit at the transformed centre.
  - `Berth(anchor, heading, slide=1.0)`: where a ship's nose rests (surface 0..1 coordinates) and the way it points (degrees clockwise from east, in the surface's frame). `slide` is how many ship lengths behind the berth its approach point lies (0 for ocean berths). `ship_pose(mount, berth) -> ShipPose(placement, approach)`.
  - `TableScene(players, focus)`: `size`, `boards` (seat -> Mount), `islands`, `table`, `ocean` berths, `card`, `banner`, `positions` (seat -> table position), `mount(surface, owner)`, `berths(zone, region)`, `berth_index(...)`, `ship_poses(state)`, `quad_of(zone, state)`, `layout`, `zone_rects`, `zones_at`, `zone_at`.
  - Ships keep one size everywhere (`SHIP_SCALE` 0.46, sized to fill the island bays). Headings are `HEADINGS` (0..345 by 15).
- `animate.py`:
  - `ship_route(start, start_approach, end, end_approach)` gives keyframe `Pose`s: back out of the old berth to its approach point, turn toward the new approach point, glide there, turn to the berth's heading, then slide in nose-first. Leaving is this reversed.
  - `pose_at(route, t)` interpolates by distance plus turning (`TURN_COST` 0.6 units per degree). The drawn heading is `snap`ped to the 15-degree images.
  - `Tween` gains `route`, `offset` and `spin`. Cargo rides at its offset in the ship's frame, turning with it, so each container stays in its hold section.
  - The `Animator` moves items absolutely and swaps a sprite's image when its prepared angle changes.
  - Speed: bot sails take `min(1600, 0.8 x delay)` ms and other pieces `min(600, 0.8 x delay)`; a human move takes 1100 ms (ship) or 350 ms, and 0 when the delay is 0. Bot moves and the human's committed moves both animate.
- `renderer.py`:
  - `set_table(size, banner_at)` and `fit()` use the scene's size.
  - Images are drawn at their angle; frames, highlights and missing-image placeholders are polygons; `sprite_at` tests `sprite.quad`.
  - `image_for(sprite, angle)`.
- `app.py`: sets the renderer's table from the scene and passes `ship_ms` for sail animations.
- `assets_index.py`: `asset_file(root, scale, asset, w, h, angle=0)` names files `<asset>[-a<angle>]-<w>x<h>.png`. `SCALES = (0.55, 0.65, 0.8, 0.95)`.
- `tools/prepare_assets.py`:
  - Usage: `python -m harbor_sim.gui.tools.prepare_assets [--zip ".../Container Game Photos.zip"] [--aid ".../instruction_graphic.png"]`. Both default to the folder above `harbor_sim/`. In this worktree, pass the main checkout's paths.
  - It turns boards and their pieces by quarter turns (exact transposes), and ships and cargo containers by the 24 headings (bicubic, canvas grown).
  - It writes the aid card as `aid-card`.
  - Result: 1,304 PNGs, 12.1 MB (s055 2.3, s065 2.8, s080 4.1, s095 5.3 MB).

The layout table (`SEATINGS`, one `Seating` per player count, via `_seating`):
- Each row gives `size`, `seats` (position 0 is the focus seat at the bottom; then turn order, clockwise from above: the next seat is on your left), the islands' centre line, the ocean berths per position, the card under the focus board, and the banner corner.
- Scales: focus board 0.8 (608x372), other boards 0.45 (342x209), islands 0.5 (250x327), ship 0.46 (106x26).
- Container Island sits left of the Off-Shore Bank, so their bays face outward to the side seats.

| players | table | positions (x, y, rotation) | ocean berths (nose x, y, heading) |
|---|---|---|---|
| 3 | 1700x1115 | you (850,611,0); left (115,285,90); right (1585,285,270) | (660,395,0) (380,360,90) (1250,395,180) |
| 4 | 1800x1380 | you (900,877,0); left (115,468,90); top (900,115,180); right (1685,468,270) | (700,661,0) (380,521,90) (1097,262,180) (1420,521,90) |
| 5 | 1800x1380 | you (900,877,0); left (115,468,90); top-left (640,115,180); top-right (1160,115,180); right (1685,468,270) | (700,661,0) (380,521,90) (850,262,0) (950,262,180) (1420,521,90) |

On a 1920x1080 screen at 150% (canvas about 1445x925 px) the window picks display scale 0.8 at 3 players and 0.65 at 4 and 5.

Berths (measured from the photos' alpha channels):
- Board notches: 4 along the top edge, `NOTCHES` at u 0.203-0.293, 0.372-0.461, 0.539-0.628, 0.707-0.797, 0.152 deep. `NOTCH_BERTHS` put the nose at each notch's inner end, heading 90 in board coordinates, so the ship points into the board whatever the rotation.
- A visitor takes a notch by where it sits: `(visitor - owner - 1) mod n`, spread over the 4 notches (3 players use notches 0 and 3).
- `DOCK(HARBOR)` is the band over the notches and the water just outside.
- Container Island: the bay `CONTAINER_BAY` (u 0-0.105, v 0.299-0.699) on its left. Off-Shore Bank: `BANK_BAY` (u 0.903-1.0, v 0.305-0.702) on its right.
- Each bay has 5 berths, heading 270 (bow up, as in `ship_scale_reference.jpg`). The first lies in the bay with its nose at the closed top end; the rest moor beside it, 0.118 island widths apart, overflowing into the water away from the islands. The dock regions cover the bay and that water.
- Bay ships take slots in seat order (a ship may shift one slot when a lower seat leaves).
- Ocean: each table position has its own berth in the open water near its board (`Seating.ocean`, in table units). `DOCK(OCEAN)` is the whole table at layer -1, so any open water accepts a ship.
- Adding a port is still one SCENE row with its `berths`.

Ship cargo:
- `HOLD_SECTIONS` are the mould's 5 hold sections, measured on the ship photos (the same mould in every colour; checked on teal and black, and the other three share teal's trim box). Edges are at u 0.236/0.341/0.453/0.564/0.674/0.786 and v 0.18-0.93.
- The `SHIP` row uses `SlotLayout(cells=HOLD_SECTIONS)`: one container per section, centred, turned 90 degrees to the hull, sized by `fit_in` to fill the narrowest section (9x19 units).
- Sections fill stern first, in a stable colour order: white, green, red, blue, yellow. The state keeps no loading order.

Other places:
- Trays turn with their board:
  - `IN_HAND(me, "bought"/HARBOR/FACTORY)` sit to the right of the board, beside the rows they feed;
  - `IN_HAND(p, None)` (the hand: returned or won containers) sits to the left;
  - the `SUPPLY` stacks sit left of the focus board.
- `BANK_BID(p, side)` trays are a shared spot right of the Bank's lower half. Trays are framed only while they exist or hold staged pieces.
- Auction tokens:
  - Unused tokens rest at `TOKEN_REST`, right of the Bank's container lots, as draggable sprites (zone `SUPPLY`, token `AUCTION_TOKEN`).
  - Drop zones are `BANK_LOT` (the 3 squares at the top) and `BANK_CASH` (the 3 round slots at the foot).
  - A played token sits on its lot: in the lot's corner on a container lot, or beside the circle on a cash lot, with the "X bids ..." caption.
- Hidden information is unchanged: everything is drawn from `display_state()` or the flow's preview.

Tests (`tests/test_scene.py`, 17 tests, about 34 s; `tests/test_gui.py`, 11 tests):
- Assets: every request exists at every scale with the turned bounding-box size; every player colour has all 24 ship headings and 4 board rotations; the cargo containers have all 24 angles; the aid card exists; the folder is under 40 MB. They load as PhotoImages.
- Transform: transform then inverse round trip at all quarter turns and the 24 headings, for three surface sizes and random scales. A surface's local "right" points along its rotation.
- Seatings: the focus board is the largest; boards, islands and the card don't overlap and stay inside the table; every board's dock edge faces the islands; the card sits under the focus board, centred.
- Hit-tests, for 3, 4 and 5 players and every focus seat:
  - every zone `zones_of` gives, and every tray (the 4 `IN_HAND` keys and every `BANK_BID`), hit-tests to itself at its centre. Exceptions: everyone's shared Bank bid tray, and a ship lying on a dock.
  - every berth of every dock (each harbor, both bays, the ocean) hit-tests to its dock at the ship's centre.
- Snaps: at the maximum counts the setup allows, every piece stays inside its rotated region (the whole piece wherever it fits), for every focus seat.
- Nose-in: every notch berth's nose lies inside its notch, the stern lies outside the board, the heading points into the board, and the approach point lies behind. The first bay ship lies inside the bay; all bay ships point up with their noses level, and overflow noses are off the island. Ocean berths are inside the table and apart.
- Cargo: for every ship colour and every heading, 5 containers each lie inside their own hold section, crosswise, at heading+90; the sections are disjoint and stern first.
- Route: a sail ends exactly on the berth, its last leg slides along the berth heading, and at sampled times every rider stays inside its section of the ship's pose.
- Tokens: the unused tokens rest beside the Bank with zone `SUPPLY`; every Bank lot and cash lot hit-tests to itself.
- Existing tests kept: the drop-zone coverage, prepared assets only, no hidden information, tweens follow events.
- GUI: the scripted drag test passes unchanged through the new geometry. A new test drags the resting auction token onto Bank lot II and starts Call Bank with that lot.
- Full suite: 234 passed in 97 s.

Demo: `python -m harbor_sim.gui --demo --auto-close`:
- 4 players, seed 7: 100 turns, 261 moves, exit 0;
- 5 players, seed 2, delay 120: 72 turns, 179 moves, exit 0, with ship animation;
- 3 players, seed 4: 91 turns, 214 moves, exit 0.

No missing images.

Screenshots, checked by eye (`C:/Users/Equus/AppData/Local/Temp/claude/s/128076291056/scratchpad/phase11/`):
- `p3_early.png` and `p3_mid.png`, `p4_early.png` and `p4_mid.png`, `p5_early.png` and `p5_mid.png`: the full tables;
- `ships_overview.png`, `ship_notch_zoom.png` (a visitor nose-in at your notch) and `ship_bays_zoom.png` (two ships in Container Island's bay, one in the Bank's);
- `ship_opponent_notch_zoom.png`: two ships nose-in at the left opponent's notches;
- `sail_sequence.png` (`sail_frame0-3.png`, `sail_docked.png`): turning, gliding at an angle, turning to 270 and sliding into the Bank bay;
- `cargo_closeups.png` (`cargo_docked_bay.png`, `cargo_ocean.png`, `cargo_sailing_angle.png`): loaded ships at display scale 0.95, compared with `example_of_ship_with_containers.webp`;
- `tokens_on_bank_lots.png`: a token on a container lot and the 5-player rest spot;
- `produce_tray.png`: the human's "New: for your factory" tray beside their board.

Decisions:
- The focus board is drawn larger (0.8) than the others (0.45), as in Phase 9, for usability. Islands, ships and opponents' boards share roughly one physical scale, so ships fill the island bays and opponents' notches, but look narrow in the larger focus board's notches.
- Sizes:
  - the canvas is height-bound: the card under your board takes about a quarter of the table's height;
  - at 4 and 5 players on a 1080p/150% screen the display scale is 0.65, so your containers are about 24 px, and those on islands and opponents' boards about 15 px.
- Ship routes are straight lines between approach points; they may cross an island's edge.
- The aid card is drawn as a plain image (`aid-card` sprite, Layer.SURFACE), so the screenshots show the real table. Phase 12 adds the hotspots.

Known issues:
- Phase 9's 1.05 display scale is gone. On screens larger than about 1900x1500 px of canvas the window stops growing the table. A larger scale costs about 7 MB.
- The table is wider than the 4/5-player layout needs, and in a wide window the canvas shows unused sea on the right. Centring the table needs care with `canvasx` in the drag tests.
- Bay ships are packed by seat order, so one may jump a slot when another leaves.
- The "Pink bids 6 containers" caption on a cash lot can overlap the neighbouring "$" plate.
- `TableScene.zone_rects`, `zones_at` and `layout` each recompute the ship poses (cheap).

Notes for Phase 12:
- The card's place is `scene.card`, a `Rect` in table units under the focus board:
  - 4 and 5 players: x 596-1204, y 1069-1373;
  - 3 players: x 546-1154, y 803-1107.
  - It is 608x304, the board's width, keeping `instruction_graphic.png`'s 1774x887 aspect.
- Hotspots: give `AID_HOTSPOTS` in the card's own 0..1 coordinates (fractions of the 1774x887 image, read straight off the graphic). Map them with `Rect.on(scene.card)`, or a `Mount(Placement(*card.center, 0, 1), (card.w, card.h))` if you want the same transform API. The card is never rotated.
- The card sprite is the `aid-card` image added in `TableScene._surfaces`. Replace it with `gui/aid.py`'s drawing, or draw the dimming and hotspots on top of it; it is prepared at every scale as `aid-card-608x304`.
- Board clicks: `scene.zone_at(x, y, state, extra=trays)` already resolves through the transforms. Use `catalog.at_zone(zone)`.
- Highlights take `Quad`s (`renderer.highlight(quads)`). Option zones come from `zone_rects(state, extra)`.
- The banner is at `scene.banner`, top-left. The side panel can shrink; the table is height-bound, so a narrower panel doesn't raise the display scale.

## Handoff: Phase 12
The human now acts in three equivalent ways: the player-aid card, board clicks (popup menus, and click-to-place inside an action) and drags. All three only select and fill in one `FlowRun` through the session and its `ActionCatalog`; there is no per-method game logic. Turns are confirmed in a dialog at every commit point. The engine is unchanged; `interact/` gained two small catalog methods and a session `back()`.

What was built:
- `gui/aid.py`, the card as an input method:
  - `Hotspot(name, rect, action, pick=None, none="")`: `rect` is in the card image's 0..1 coordinates, written as pixels of the 1774x887 `instruction_graphic.png` through `_px`. `pick` narrows the action to some options of its flow's first choice; `none` is the reason when nothing fits.
  - `AID_HOTSPOTS` (the table below), `TURN_STEPS` (the banner's three stages, keyed by `state.Stage`).
  - `hotspot_entries(catalog, hotspot)`: the action's catalog entries, split by `catalog.choices` and filtered by `pick`. `availability(catalog, by_action, hotspot)`: `by_action()`'s answer, and also unavailable when a narrowed hotspot has no entry. `menu_label(entry)` adds the $1 wage to Produce.
  - `AidCard(renderer, rect)`:
    - `sprites(state, human)`: your scoring card left of the card (moved off the side panel) and "Your actions: N of 2 used" to its right;
    - `draw(catalog, stage)`: unavailable panels covered by a crop of the darkened card (`aid-card-dim`, cropped with Tk's photo `copy -from`; a stipple fallback if it is missing), the current turn step outlined, and the END TURN button;
    - `hotspot_at(x, y)`, `hotspot_rect(h)`, `tooltip(h)` ("Produce: once per turn", or "...: click to start"), and `state` (each hotspot's availability as last drawn).
- `interact/catalog.py`:
  - `choices(entry)`: an entry split by its flow's first choice, one entry per option (one if it filled itself in);
  - `flow_zones()`: the running flow's current places, for the dashed highlight;
  - `at_zone` no longer lists a bare flow entry after the same flow's filled-in choice (it listed "Reprice: factory store" and "Reprice").
- `interact/session.py`:
  - `can_back` and `back()`: take back the turn's latest move and reopen its flow one step before the end. The finished flow is kept in the transaction note.
  - A move played outside the running flow (`play`, `_play_human`) now ends that flow.
- `gui/drag.py`:
  - A press and release within `CLICK_SLOP` (4 px) is a click, handed to `host.click(x, y, piece)`. A release without its press (the click that closes a popup) is ignored, and so is a sweep across empty table.
  - `Selected` and `select()` hold a clicked piece for click-to-place, with its targets outlined. Drags are unchanged.
- `gui/app.py`:
  - `click()` routes a click in this order:
    1. a card hotspot (`card_click`);
    2. a held piece goes to the clicked target (`session.drop`, the same as a drag);
    3. a piece the running flow can move is selected;
    4. a place that is an option of the running Choose step chooses it (a menu if there are several);
    5. otherwise `at_zone(zone)` gives a popup menu, or runs a single entry at once. A piece with no menu entries but with drag targets is selected instead (your ship at sea: click it, then a dock).
  - Board menus are refused while an action with progress is running ("finish or cancel the current action first").
  - `offer(rows, at)` and `post_menu(menu, x, y)` (`tk_popup`; tests replace it). `menu` and `menu_entries` hold the last menu.
  - Side panel: only "Your move" (the step's prompt, option buttons or amount box, Done, Back, Cancel, the red reason), Undo, End turn, the log, the bot delay with Pause, and New game. The status line is the table banner; the seed, turn and counters are in the window title.
  - An answer to another player's decision (bid, outcome, reshelve, place in Bank, seize) opens its flow by itself (`_start_answer`), unless it would finish with no choice made.
  - `ConfirmDialog` (`gui/dialogs.py`) opens whenever `session.pending_commit` is set. It shows the reason and the turn's actions (`describe.option_text`), with Confirm, Undo last and Back (only when `session.can_back`). Closing it is Undo last. End turn (side panel or card button) always reaches it.
  - `_hover` shows the card tooltips (drawn on the canvas, tag `tooltip`). The running flow's places are outlined with a dashed line (tag `flow`) after every redraw, so a card click highlights the board places involved.
  - Scrollbars appear only when the table overflows the canvas.
- `gui/renderer.py`: `origin` centres the table in the canvas (`fit` sets it; `to_canvas`/`to_table` include it). The canvas background is the sea, so the margins are continuous water. `highlight(quads, tag, dash)`, `tooltip(x, y, text)`, `overflows(w, h)`.
- `gui/scene.py`:
  - Tighter seatings: 3 players 1700x1088 (was 1115), 4 and 5 players 1800x1362 (was 1380). The islands, the focus board and the top boards moved up; the 3-player side boards stay at y 285 (their hand tray reaches toward the table edge).
  - Ocean berths moved with them: 3p (660,367) (380,360) (1250,367); 4p (700,647) (380,508) (1097,252) (1420,508); 5p (700,647) (380,508) (850,252) (950,252) (1420,508).
  - `TOKEN_REST` is now right beside the Bank's container lots (Bank u 1.03-1.45, v 0.02-0.2). The `BANK_BID` trays sit right beside its foot (u 1.03-1.33 and 1.36-1.66, v 0.745-1.0), below the bay's moored ships.
  - A cash-lot bid caption ("Orange bids 3 containers") is drawn at `CASH_BID_CAPTION`, above the bid trays and clear of the "$" plates.
  - `AID_DIM_ASSET` is requested with the card.
- `gui/assets_index.py`: `SCALES = (0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.875, 0.95)` (0.875 is folder `s088`).
- `gui/tools/prepare_assets.py`: `dimmed()` writes `aid-card-dim` (colour 0.25, brightness 0.42, blended 30% toward the sea).
  - Rerun result: 2,616 PNGs, 24.7 MB. The 1,304 existing files are byte-identical; 1,312 are new.

The hotspot table (`AID_HOTSPOTS`; pixels of the 1774x887 card; none overlap):
| hotspot | x0,y0 - x1,y1 | CardAction | narrowed to |
|---|---|---|---|
| Build A: a factory | 13,123 - 265,380 | Build | factory colours (a menu with costs) |
| Build B: a warehouse | 13,380 - 265,581 | Build | the warehouse |
| Produce | 269,123 - 506,581 | Produce | |
| Factory Purchase | 511,123 - 750,581 | Factory Purchase | |
| Harbor Purchase | 755,123 - 1005,581 | Harbor Purchase | |
| Sail | 1010,123 - 1242,581 | Sail | |
| Reprice | 1247,123 - 1487,581 | Reprice | |
| Call Bank | 1492,123 - 1762,826 | Call Bank | |
| Request Loan (free actions, line 1 with the title) | 20,657 - 527,768 | Request loan | |
| Repay Loan (free actions, line 2) | 20,768 - 527,828 | Repay loan | |
| Container Island (anchor box) | 561,658 - 860,824 | Sail | to Container Island |
| Off-Shore Bank (anchor box) | 875,658 - 1159,824 | Load from holding | |
| Opponent's Harbor (anchor box) | 1173,658 - 1466,824 | Sail | to an opponent's harbor (a menu if several) |
| End turn (a drawn button in the empty strip right of the legend) | 340,586 - 700,646 | End turn | |

The TURN STEPS banner: 1 at 455,34 - 852,106; 2 at 858,34 - 1278,106; 3 at 1284,34 - 1758,106.

Display scale on a 1920x1080 screen at 150% (canvas about 1555x960 px): 0.7 at 4 and 5 players (was 0.65), and 0.875 at 3 players (was 0.8). The table is centred, with equal sea margins left and right.

Tests: `tests/test_input.py` has 8 tests (about 15 s). `tests/test_gui.py`'s `Pointer` now maps through `renderer.to_canvas` (the centring offset) and gained `click()`. The `window` fixture with `capfd.disabled()` is unchanged, and `test_input.py` reuses it.
- Hotspots: every rectangle lies within the card and none overlap; the banner stages don't overlap them. Every `CardAction` in `by_action()` has a hotspot.
- Dimming: at the human's action decisions in random 3/4/5-player games, every unnarrowed hotspot's availability equals `by_action()`. A narrowed one is available exactly when its action is and it has entries, which all satisfy `pick`. Every unavailable hotspot has a reason.
- Drawn card: `app.aid.state` matches `availability`, with one dim image per dimmed panel. Hovering Repay Loan shows "Repay Loan: no loan to repay", and clicking it only says so. The current stage is outlined.
- Board clicks: in sampled 4p and 3p states, a click at the centre of each sampled zone offers exactly `at_zone(zone)` (minus the running entry), as menu labels. The zones: your factory and warehouse tracks, your factory and harbor lots, opponents' factory lots and docks, the Bank and Container Island docks, the 3 Bank lots and 3 cash lots. A zone with no entries offers nothing. Every kind was exercised.
- A board menu starts the chosen entry: the factory track lists "Build: <colour> factory ($6)"; your factory lot lists "Produce (pay the $1 wage)" and "Reprice: factory store".
- The same turn three ways, on a real Tk root through `session` and `app`. A crafted 4p state where you hold a loan you could repay, so two actions don't end the turn. Build a factory, then Produce, then End turn and Confirm in the dialog:
  - (a) card: Build A's menu, the Produce panel and Done, then the card's END TURN;
  - (b) board: the factory track's menu, your factory lot's menu (Produce), click-to-place of each new container, Done, and the End turn button;
  - (c) drags: the factory from the supply to the track; a stored container to $3 and back, which starts Produce; the new containers onto their lots; Done; End turn.

  The three committed states are equal.
- Confirmations: in random 3p and 4p games, after every human action the dialog is open exactly when `pending_commit` is set. Undo last restores the state before that move exactly (30% of the time), Confirm commits, and answers never open it. "You end your turn" and "your actions are used up" were both seen.
- Back: after Produce and a sail to the Bank, the dialog offers Back, which reopens the Sail at "Sail to" with the state after Produce. A delivery opens the dialog with "your delivery starts an auction and ends your turn", and Undo last restores the state.
- Full suite: 242 passed in 106 s.

Demo: `python -m harbor_sim.gui --demo --auto-close` (4 players, random seed) finished: 81 turns, 194 moves, exit 0, no missing images. A refresh on the human's turn takes about 6 ms.

Screenshots, checked by eye (`C:/Users/Equus/AppData/Local/Temp/claude/s/128076291056/scratchpad/phase12/`):
- `table4_window.png`, `table5_window.png`, `table3_window.png`: the whole window. The table is centred and fills the height (scales 0.7, 0.7 and 0.875), the side panel is slim, and the scoring card and "actions used" sit beside the card.
- `card_dimmed_tooltip.png`: after Produce, Produce, Harbor Purchase, Repay Loan and two anchor boxes are dimmed, with the tooltip "Produce: once per turn". "Your actions: 1 of 2 used"; stage 3 is outlined.
- `board_click_factory_track.png`: the popup on your factory track, "Build: white/green/red/yellow factory ($6)".
- `click_to_place_produce.png`: in a Produce, the new container in the "New: for your factory" tray is selected and the four factory lots light up.
- `end_turn_confirm.png`: the End turn dialog ("Confirm your turn: you end your turn. 1. Ends the turn", Confirm, Undo last). The card is dimmed behind it.
- `cash_lot_caption.png`: a cash-lot auction. The caption sits above the bid trays, the bid containers sit in "Bid: factory", and the token rest sits beside the container lots.

Decisions:
- End turn has no panel on the card, so it is a drawn button in the card's empty strip right of the "limit once per turn" legend. That gives every `by_action()` action a hotspot.
- The Off-Shore Bank anchor box is "Load from holding", as in Phase 10's `by_action`. The Container Island and Opponent's Harbor boxes are Sails narrowed to those docks.
- Clicking a panel whose action has a single entry starts it at once. The flow's first step then shows its options in the panel, and its places are outlined on the board. Menus appear only when a hotspot or place stands for several entries.
- Placements need Done in every method (the side panel's Done), as Phase 10's flows require. The card test uses Done for Produce's default prices; the board and drag tests place the containers where Done would.
- Back in the confirm dialog reopens the latest action at its last step, and is offered only when that action came from a flow with recorded steps. Undo last always takes the whole move back.
- The scoring card moved from the side panel onto the table, left of the aid card.

Known issues:
- Windows popup menus are modal: `tk_popup` blocks until the menu closes. Tests replace `post_menu`.
- During the screenshot runs, a stray "Nothing to do there now." appeared once after a popup closed. A real pointer event outside the script is the likely cause; it did not reproduce under tracing. Releases without a press are ignored.
- The END TURN button and the card text are small at scale 0.7 (the card is 425 px wide). Hover tooltips help.
- While the turn awaits confirmation, the "actions used" plate shows the next player's provisional count (e.g. "Teal's actions: 0 of 2 used") behind the dialog.
- The table is still height-bound on wide screens, so there are sea margins left and right. The card under your board takes about 22% of the table's height.
- The assets folder is now 30 MB on disk (24.7 MB of PNG data), under the 40 MB budget; there are 4 more scale folders to commit.

## Phase 13: Bigger table, move panel on the table, keyboard play and multi-select
- Resize: keep the seating (islands in the middle, opponents around them facing the centre, the human at the bottom with the card under the board). Enlarge the opponents' boards, the islands and the ships; the human's board stays the largest. Tune `SEATINGS` for 3, 4 and 5 players at 1920x1080 (100% and 150% display scaling) and 1366x768.
- Move panel on the table: "Your move" sits right of the human's board, bottom right, with the prompt, options or amount box, Done, Back, Cancel, Undo and End turn. The log, bot delay, Pause and New game go somewhere sensible; the freed width goes to the table.
- Keyboard play, one scheme everywhere: digits are prices (1-4 factory, 2-6 harbor); arrows and Tab navigate; Space picks or selects; Enter is Done or confirm; Backspace undoes the last placement; Escape goes back or cancels; option lists work by arrows or digits; action letters B, P, F, H, S, R, C, L, and End turn; an on-screen key hint for the current step. One controller in the GUI layer reads the `FlowRun` step and the catalog; bindings are a data table, with no per-action handlers. Mouse and drags keep working and stay in sync with the keyboard highlight.
- Multi-select: Ctrl+click toggles a container; Shift+click selects a range and/or a box drawn on empty table. Dragging a selected container moves the selection; clicking a place moves it there. The selection shows clearly, with a count. Keys: Space toggles, Shift+arrow extends, Ctrl+A selects all, a digit moves the selection. In picking steps the selection is the pick and Enter confirms. One selection model for mouse and keyboard; a group move is successive `FlowRun` place gestures, refused atomically with the reason; Backspace and Undo treat it as one step.
- Design it by trying it: play real turns with synthetic key events on the real window, screenshot them, judge them as a player would, and revise at least twice. Record keypress counts before and after.
- Tests: key-only turns equal session moves (Produce, Factory Purchase with harbor pricing, Harbor Purchase at a port, Reprice, a Bank container bid, End turn with confirm); disallowed price digits are refused and change nothing; 3, 4 and 5 players fit the window sizes, with the move panel right of the human's board and clear of the pieces; group moves (Ctrl-click drag, keyboard select plus digit, refused group, group picks in a purchase) equal single moves.
- Update HOW_TO_PLAY.md: keyboard section with a key table and an example turn, multi-select, the new layout.

## Handoff: Phase 13
The table is larger, both panels sit on it, and the whole game can be played from the keyboard. Several containers can be selected and moved together with the mouse or the keys. The engine is unchanged. `interact/` gained one flow op (`group`).

What was built:
- `gui/scene.py`:
  - `OPPONENT_SCALE` 0.55 (was 0.45), `ISLAND_SCALE` 0.6 (was 0.5), `SHIP_SCALE` 0.55 (was 0.46). `HUMAN_SCALE` stays 0.8.
  - New `SEATINGS`: 3 and 4 players 2120x1141, 5 players 2380x1350. Side opponents sit high, beside the islands. The islands are split by a channel (440 units; 700 at 5 players) where docked ships lie.
  - `_seating(size, seats, islands, ocean, hands)` derives two rects:
    - `panel`: right of the human's board, to the table's bottom-right corner;
    - `side`: left of the supply, to the bottom-left corner.
  - `Seating.banner` and `TableScene.banner` are gone; `TableScene.panel` and `.side` replace them.
  - Opponents' "In hand" trays get a spot beside their board (`seating.hands`, `TableScene._opponent_hand`).
  - The supply sits a little further left (`SUPPLY_LEFT`).
- `gui/assets_index.py`: `SCALES` adds 0.5, for 5 players at 1366x768. Assets rebuilt with `prepare_assets`: 2,943 PNGs, 32.3 MiB of PNG data, 39 MB on disk. Many piece files changed size, so git shows about 2,360 deletions and new files.
- `gui/renderer.py`: the banner drawing is removed; `set_table(size)` takes only the size.
- `gui/app.py`:
  - Both panels are Tk frames embedded on the canvas (`create_window`) at `scene.panel` and `scene.side`, re-placed after every draw. There is no separate side column, so the table gets the full window width.
  - "Your move" holds the status line (the old table banner), the step and its numbered options ("▶" marks the keyboard highlight; two columns past four), the amount box, Done, Back, Cancel, "N selected ($cost)", Undo, End turn (E), the red reason and the key hint.
  - The side panel holds the log, the bot delay, Pause and New game. Buttons take no focus, so keys always reach the table.
  - `show_keys()` draws the highlighted container (white frame), the selection (cyan frames), and the target lots with their prices while pricing. In a list, it outlines the highlighted option's places in white.
  - `move_selection(dst=None, price=None)` moves the selection, or the highlighted container, in one `group` op. A price not among `selection.prices()` is refused before the flow is touched: "No $7 lot for this container: use $1/$2/$3/$4."
  - `take_selection()` (Enter in a picking step) and `done()` (the Done button) take the selection first, then finish the step.
  - `click(x, y, piece, state)`: Ctrl+click toggles, Shift+click selects the run from the highlighted one, and clicking a place with several selected moves them all. `band()` selects what a box drawn on empty table covers (Ctrl adds). `drop_group(dst)` handles a group drag.
- `gui/select.py` (new): `Selection`, the one selection model shared by mouse and keyboard.
  - `refresh(sprites, flow)` lists the containers the current Place step can move, grouped by place: trays, then my own lots, then the rest, cheapest first.
  - It keeps a cursor and the chosen items. After a move the cursor follows the same piece, else the same spot, else the piece just moved.
  - It offers `step`, `jump`, `toggle`, `extend`, `range_to`, `select_all` (here, then everything) and `moves(items, dst, price)`. `moves` builds the group's gestures: each container onto its own store's lot of that price, or to a place, or to its one target.
- `gui/keys.py` (new): `Mode` (WAIT, IDLE, CHOOSE, AMOUNT, PRICE, PICK) comes from the session and the flow step alone. `KEYS` is the binding table (keys, modes, command, modifiers, hint). `KeyboardController.key(event)` finds the row and runs its command through the same entry points as the card and drags (`start_entry`, `flow_op`, `end_turn`, `undo`). The hint line is assembled from the rows that apply.
- `gui/drag.py`: press and release keep Shift/Ctrl (`state`). Dragging a selected container carries the whole selection, onto the targets that all of them share (`selection.all_targets()`). A press on empty table draws a dashed band, tagged `band`.
- `interact/flows.py`: `FlowRun.group(moves)`, each move `(token, src, dst or None, count)`; `dst` None means the piece's single target.
  - It is one history entry, so Back and Backspace take a group back as one step.
  - A refusal replays the history, so nothing moves.
  - When a group runs out of targets (cash, room), the last place is tried, so the reason is the real one ("Not enough cash.").
- `interact/session.py`: `flow_step("group", moves)`.

The key scheme (final):
| Key | Mode | Does | Why |
|---|---|---|---|
| B P F H S R C L | idle, choose | start that card action | the initials on the card; also work inside a list, so a wrong start is one key to fix |
| E, + / − | idle | end turn, loan / repay | E is printed on the button; +/− read as borrow and repay |
| digits | choose | option k | options are numbered in the panel |
| digits | price | the price lot | prices are printed on the lots and are what the player thinks in. A container already on that price counts as allowed |
| digits | amount | type the bid | |
| ↑↓, Tab/Shift+Tab | choose | move the highlight | |
| ←→ | price, pick | container within a place | places are rows on the board |
| Tab/↓, Shift+Tab/↑ | price, pick | next/previous place (wraps) | reaching another seller's lot or the tray takes one key |
| Space | price, pick | select / let go | pick and select are one concept |
| Shift+←→ | price, pick | extend the selection | |
| Ctrl+A | price, pick | all in this place; again for all | the second press covers "buy everything" |
| Enter | all | choose / set / take the selection and Done / Done | Enter always finishes the step |
| Backspace | flow, idle | undo the last placement or choice, or the last action | the same as Back and Undo |
| Esc | flow | clear the selection, else cancel the action | |

Trials, with synthetic key events on the real window, a crafted 4-player state and screenshots:
- Round 1 (first scheme, single picks only): Produce with 3 containers took 5 keys (P 1 2 3 Enter). A Factory Purchase of 3 with harbor pricing took 12. Problems:
  - the cursor jumped to another lot after each Reprice move;
  - the hint offered prices "2/4/5/6", missing the source lot's own price;
  - the frames were too thin to see on the photos;
  - lots were ordered by screen position, not price;
  - a Sail to "Pink's harbor" finished without buying, because the stock was at Teal's (option 3).
- Round 2 fixed the cursor rule, the hint prices, the frame widths, the cheapest-first order, and Ctrl+A twice for all.
- Round 3 key counts:

  | turn | keys |
  |---|---|
  | Produce 3 | 5 (P 1 2 3 Enter), or 4 as a group (P Ctrl+A 2 Enter) |
  | Factory Purchase 3 plus pricing | 9 as a group (F Enter Ctrl+A Ctrl+A Enter 5 5 6 Enter), 12 single |
  | Sail plus Harbor Purchase of 2 | 6 (S 3 Space Tab Space Enter) |
  | Reprice 2 | 6 (R 6 5 Tab 2 Enter) |
  | Bank container bid | 4 (C 3 Space Enter) |
  | delivery bid | 3 (3 Enter Enter) |
  | End turn | 2 (E, Enter in the dialog) |
  | price 7 in a Produce | refused with the allowed prices; state unchanged |

- Mouse trials, in gestures (a drag, a click or a button). Starting the action counts as 1.

  | turn | single | Ctrl+click | Shift+click | box |
  |---|---|---|---|---|
  | Produce 3 | 5 | 6 | 5 | 4 |
  | buy 3 plus pricing | 9 | 10 | | 6 |
  | Reprice 2 | 4 | 5 | | 4 |

  Kept: the box, for groups that sit together (it is the only gesture that saves clicks); Ctrl+click, for scattered picks; Shift+click, a range within one place. Found in this round: Done ignored the selection in a picking step. Done now takes it, as Enter does.
- Screenshots: `C:/Users/Equus/AppData/Local/Temp/claude/s/128076291056/scratchpad/phase13/`.
  - `v1_table4.png`: the new 4-player layout.
  - `r3_*.png`: round 3.
    - `r3_produce.png`, `r3_produce_group.png`: the tray cursor, the price badges and the selection.
    - `r3_factory_selected.png`, `r3_factory_price.png`: "3 selected ($8)", then the harbor pricing.
    - `r3_sail_selected.png`: two harbor lots chosen at Teal's.
    - `r3_reprice_moved.png`: the cursor stays on the moved piece.
    - `r3_bank_pick.png`: the Bank bid pick.
    - `r3_bid_loans.png`: the delivery bid's loans step.
    - `r3_end_confirm.png`: the confirm dialog.
    - `r3_refused.png`: the price 7 refusal.
  - `m_produce_ctrl.png`, `m_produce_band.png`: the mouse trials.
  - `final_5p_produce.png`, `final_3p_produce.png`: 5 and 3 players at 1920x1080, 150%.

Tests (`tests/test_keys.py`, new; `tests/test_scene.py`):
- Six key-only turns produce the same `turn_moves()` and state `repr` as `GameSession.play` of the same moves: Produce, Factory Purchase with harbor pricing, Harbor Purchase at a port, Sail with a Harbor Purchase, Reprice, and a Bank container bid.
- End turn by keys opens the dialog; Enter confirms; the committed state matches.
- A disallowed price digit is refused with the reason and changes nothing. The hint follows the step.
- Keyboard group (Ctrl+A, 2) equals 2 2 2; Backspace takes the group back as one step.
- A Ctrl+click group drag equals the single moves.
- Group picks and a box selection in a purchase equal the key picks and the session move.
- A refused group (not enough cash for all 3) leaves the state, the flow's count and its choices unchanged, with "Not enough cash."
- `FlowRun.group` is atomic and goes back in one step.
- Layout: 3, 4 and 5 players pick scale 0.875/0.875/0.7 on a 1900x1000 canvas, 0.8/0.8/0.7 at 1900x960 and 0.6/0.6/0.5 at 1346x688. For every focus seat, in sampled states, the move panel lies right of the human's board and the log left of it. Both are inside the table and clear of boards, islands, the card, every zone rect and every sprite.
- Full suite: 257 passed in 139 s.

Demo: `python -m harbor_sim.gui --demo --auto-close` finished (76 turns, 185 moves, exit 0).

Known issues:
- Answering other players' decisions works by keys only once its flow is open in the panel. With no flow (WAIT), keys do nothing.
- Multi-select works only inside a running Place step. A drag outside an action still moves one piece.
- The confirm dialog binds only Enter (Confirm); Escape is not bound there.
- The window opens at nearly the full screen size (`screen - 20` by `screen - 80 x zoom`).
- At 1366x768, 5 players draw at scale 0.5, where the card text is hard to read.
- Assets are 39 MB on disk, near the 40 MB budget.

## Handoff: Phase 14 (partial)

Stopped early: the user redirected the table design (equal grid, one pixel size, personality, calm tiles, natural islands; see the plan file). Committed as a checkpoint.

**Built and reusable**
- `gui/tools/pixel/slices.py`: reads the Pixel Harbor zips (`--pack`), renders voxel slices at any angle with a screen-up lift, sharp scaling (nearest to the next whole multiple, then area-averaged), outlines.
- `gui/tools/pixel/palette.py`: recolour maps for the 5 container colours (white by recolour) and the player hulls; the pack's outline and shade.
- `gui/tools/pixel/pieces.py`: containers, grey warehouse, a procedural sawtooth factory in the container colour, tokens; the recipe table and fit rules.
- `gui/tools/pixel/font.py`, `gui/skins.py` (photo and pixel skins as data), the `prepare_assets.py --skin pixel --pack <dir>` build (2,916 images, about 9 MB on disk in `gui/assets/pixel/`, git-ignored).
- Board numbers come out of the art: `BOARD_MARKS` and the `printed` flag. Lot prices, unbuilt track costs and storage numbers are upright text from state.

**Tied to the old geometry (to be redone in the grid redesign)**
- `gui/tools/pixel/compose.py` (boards, islands, quarter-turn finishing), the ship's bay layout, and the mark positions in `scene.py`.

**Feedback handled:** trucks and trains removed, factories redrawn, whole-hexagon pads, clean company signs, no baked numerals, no money art, lighter pads, neutral hold decks.

**Checks:** full suite 269 passed (after fixing the PNG signature constant in `test_pixel_assets.py`); `--demo --auto-close` exits 0 with the pixel skin.

## Handoff: Phase 15 (the approved pixel table in the game)

The approved art, the strait layout and the control strip are wired into the window. `python -m harbor_sim.gui` opens the pixel table full screen at a whole-number scale (3x at 1080p). Five-player games, and `--skin photo`, use the photo table with the player-aid card and the move panel.

**How it fits together**
- **The art makes its own pieces.** `gui/tools/pixel/art/layers.py` gives each cell one ordered step list. The static steps are drawn once into a backdrop. The live steps (buildings, plots, lot cargo, panel numbers, ships, holds, Bank lots and bids, island pads) become RGBA pieces: what the step changes, with the later static shadows on it. The backdrop plus its pieces equals the approved render, pixel for pixel; `test_pixel_art.py` checks every board case, the Bank and the island.
- **`table.Table(seats)`** is one seating's backdrop and piece cache. `artimages.load_table` caches it in `gui/assets/art/table-<key>.npz`, which is git-ignored. The key is a hash of the art code, the seating and the seed. A cold build takes about 2-3 s, and the window shows "Preparing the table..." meanwhile.
- **`gui/artscene.py` ArtScene** has TableScene's interface: `layout`, `zones_at`, `zone_at`, `zone_rects`, `quad_of`, `ship_poses`, `stacked`, `size`. Its zone rectangles come from the art modules' own geometry.
  - Seats: the focus seat bottom left, then clockwise (top left, top right, bottom right); at 3 players the bottom right is open sea.
  - Ships always face east (`Sprite.sideways`). Each seat has a home anchorage place in the strait.
  - New small items, pending the user's approval: tray frames, BID chips on the roads, the "+n" chip in a full pad's bottom row (8 containers shown), the coin that flies with a payment, the auction token on the BANK button.
- **`gui/artimages.py` ArtImages** gives the renderer images without files. Each sprite's RGBA is scaled N times with numpy and becomes a PhotoImage. `fit_scale` gives the largest whole N that fits. `pixel_exact` places sprites by their top-left corner. The `ui` factor sizes lines and native text.
- **`renderer.py`** has the integer mode: `use(skin, images)`, `ui(size)` and a tooltip that flips above near the bottom.
- **`gui/strip.py`** holds the strip. `StripPainter` paints the approved mock (sheets 06h-06j) at 1x and records its hotspots as data. `StripChrome` puts it in the window:
  - the strip sprite and its native text;
  - the flow bar: options as buttons, or a menu; for an amount, - and +;
  - the toast;
  - the LOG overlay, closed by Esc;
  - the menu: bot delay, Pause, New game, Rules, Keyboard shortcuts.

  BUILD lists the build choices, as the card's Build halves did. LOAN and REPAY share a chip when both are possible.
- **`gui/legacy.py` LegacyChrome** is the old card, the move panel and the log, unchanged in behaviour. The app calls whichever chrome the game's skin needs through one face: `start`, `sprites`, `place`, `draw`, `refresh`, `hotspot_at`, `tooltip`, `click`, `message`/`message_text`, `paused_changed`, `log_clear`/`log_append`.
- **`animate.py`**: `ship_route(..., sideways=True)` goes out, along the passage row and in, without turning. `make_way` slides a ship anchored across the route aside and back, using timed keyframes (`Tween.times`). On the pixel table pieces move in whole logical pixels.
- **Keys**: F11 turns full screen on and off, `?` opens the shortcuts, and Esc closes the log first.

**Removed**: the Phase 14 pack pipeline (`tools/pixel/compose.py`, `pieces.py`, `slices.py`, `palette.py`, `prepare_assets --skin pixel`), the `pixel` skin, the scene's board marks (`BOARD_MARKS`, `printed`), and `test_pixel_assets.py` and `test_board_marks.py`. `tools/pixel/font.py` and `tools/pixel/art/` stay.

**Also in this phase (from play-testing)**
- Your colour: `setup_game(colors=...)`, `GameConfig.colors` and a "Your colour" box in the setup dialog. The deal does not depend on the colours.
- Picking by number: in a picking step each container shows a number badge; its digit (0 for the tenth) toggles it, and Enter takes everything selected. Before, Enter took only the highlighted container.
- Delivery bids are shown on the bid chip ("BID $n") once placed, and the outcome step lists them ("bids: Pink $15, Teal $12") with the amounts on its buttons ("accept Pink's $15 (+$30)", "buy out for $15 (2 loans)").
- Game over: the strip names the winner and the totals, and the menu gets "Final scores" to reopen the score table.
- A Container Island pad with more than 10 containers shows 8 and a "+n" chip.

**Decisions**
- Pillow is now a runtime dependency of the GUI: the approved art library draws with it (palette snapping, text, logos), and ArtImages makes PhotoImages with `ImageTk`. The engine, the bots and everything outside `gui/` stay standard library and numpy.
- The pixel table is full screen, because a 1080p screen fits 3x only without the taskbar and title bar. `--auto-close` runs stay in a window.
- The photo table stays for 5 players until a five-seat strait layout is drawn and approved.

**Known differences**
- The FOUR compose differs from the approved sheet by 1545 strait pixels (deep to deep_dk): the depth pass now runs before the ships, so it no longer depends on where ships are.
- A sealed delivery bid is set by clicking the amount button (or Enter), not with a Set button.

**Checks**
- New tests: `test_art_scene.py` (zones hit-test to themselves, pieces on the table above the strip, ships face east, only the master palette, make-way never overlaps) and `test_strip.py`.
- `test_gui`, `test_input` and `test_keys` run on the pixel table. The card test runs on a photo window (`photo_window` fixture).
- `--demo --auto-close` exits 0 at 3, 4 and 5 players with no missing images.
- At 3x a redraw takes about 20-25 ms, and a refresh with the strip about 100-160 ms.
- In-game screenshots are in `art_review/07_ingame_*`.

## Phase 16: the window and the guided actions split by responsibility

No behaviour changed. Earlier sections name the files as they were then.

- **Window:** `gui/app.py` keeps the window, the start of a game, the drawing order and the log feed. `human_play.py` holds the human's moves, `pacing.py` the rivals' turns in time, `highlights.py` the marks on the table and `launch.py` the command line.
- **Photo table:** the old `gui/scene.py` is now `geometry.py`, `sprites.py`, `photo_layout.py`, `photo_assets.py` and `photo_scene.py`.
- **Pixel table:** `art_layout.py` knows where everything lies, `artscene.py` draws it and `workings.py` lists what moves.
- **Strip:** `strip_painter.py` paints, `strip_view.py` decides what to show and `strip.py` puts it in the window. The log is `game_log.py` and the menu `game_menu.py`.
- **Board art:** `board.py` puts the steps in order. The parts are `board_layout.py`, `companies.py`, `board_ground.py`, `buildings.py`, `landmarks.py`, `moorings.py` and `board_panel.py`.
- **Guided actions:** `interact/flows.py` is the data and `flow_run.py` the engine. The bots are in `bots.py`, the game record in `game_record.py` and the reading of rivals in `rival_reading.py`.
- **Evolved bot:** it reads its exact parameters from `agents/evolved/best_params.json`, which is tracked.
