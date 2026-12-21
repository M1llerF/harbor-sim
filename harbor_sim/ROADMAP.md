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
