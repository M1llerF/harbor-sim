# Competitive AI development: architecture and rules

Status: proposed 2026-12-22 by the orchestrator. The user delegated approval to the orchestrator
(they were asleep), and the orchestrator approved it after Phase 0 passed (see `## Approval`).
Developers: this file is your rulebook. Read all of it.

## 1. What exists (audit summary)

- **Engine.** `harbor_sim/` (Python 3.14 + numpy). `setup_game`, `engine.apply/step`
  (raises `IllegalMove`, leaves the state untouched), `movegen.legal_moves(state, pricing)`, `final_scores`.
  The engine is deterministic after setup: the only randomness is the deal in `setup_game`
  (Bank containers, starting factory colours, scoring cards, first player), all from one `random.Random(seed)`.
- **Hidden information already modelled.** `view.observe(state, seat) -> PlayerView` gives a redacted clone:
  opponents' scoring cards are blanked, and unrevealed sealed delivery bids (normal and runoff) are
  withdrawn together with the cash and loans that paid for them. `determinize(view, rng)` deals opponents
  random cards from the cards the viewer doesn't hold. The event journal (`events.py`) has per-event
  visibility.
- **Agents.** `Agent.choose(view, moves)`. `RandomAgent`, `HeuristicAgent` (one-ply search over a
  hand-built state value, 23 tunable `HeuristicParams`). Evolved parameter sets: `runs/best_params.json`
  (4p), `runs/evolve_check3p`, `runs/evolve_check5p`. The evolved 4p agent beats the hand-tuned
  default 58.8% of 4p games (fair share 25%) and random play about 100%. Details: `runs/strategy_report.md`.
- **Tournament.** `tournament.run_tournament` (seeded, seat rotation, multiprocessing, Wilson CIs) and
  `search/evolve.py` (CMA-ES with checkpoints).
- **Speed.** About 0.4 / 0.6 / 0.85 s per heuristic game at 3/4/5 players on one core.

### Weaknesses the audit found in the existing interface

1. **No technical enforcement.** `play_game` calls `agent.choose` inside the referee process. The real
   `GameState` is one stack frame up (`sys._getframe(1).f_locals["state"]`) and reachable through `gc`.
   The agent's `pricing` object is even called *on the real state* by movegen. Hidden information was
   protected by convention only.
2. **Seeds leak the deal.** Tournament seeds are small, predictable integers
   (`(seed*10+players)*1e6+index`). The public part of the deal (Bank colours, starting factories,
   first player) comes from the same RNG as the scoring cards. A bot that knew or guessed the seed
   range could rebuild the deal and read every scoring card.
3. **Public history is missing in normal play.** The journal is off outside the GUI, so `view.events`
   is empty. A bot sees only snapshots at its own decisions, so moves made between them were lost
   (for example, which opponent bought what).
4. **Cash.** The rulebook says cash is kept secret in the hand. The view shows every player's cash, on
   the grounds that every payment is public. That claim was never tested (now it is: see section 3).

## 2. Phase 0: the sandboxed observation interface (`harbor_sim/arena/`)

The engine is unchanged. The arena wraps it.

- **One OS process per seat.** Each bot runs in its own Python process (`arena/host.py`) and talks to
  the referee only over its stdin/stdout pipes. The real game state exists only in the referee's memory.
- **Wire protocol.**
  - Referee to bot: a pickled `Observation`. The bot trusts the referee.
  - Bot to referee: a JSON move, decoded by a strict whitelist codec (`arena/codec.py`). The referee never
    unpickles anything a bot sends. The referee validates every move with `engine.step` on the real
    state, so the engine's own rules are the only legality check. No game logic is duplicated.
- **`Observation`** (`arena/observation.py`), for the deciding seat only:
  - `view`: the engine's existing `PlayerView` (redacted state, own card, `sealed_bidders`).
  - `history`: the public records since this seat's previous observation:
    - every move with its actor, though another seat's unrevealed `Bid` is replaced by `SealedBid(actor, runoff)`,
    - the public journal events, plus this seat's own private ones.
  - `clock`: the seat's remaining time bank and the per-decision limit.
  - Legal moves are not sent. The SDK computes `legal_moves(obs.view.state, pricing)` locally. This
    list provably equals the real state's for the viewer's decision (tested). Bots may also submit any
    other move (custom layouts, bids). The referee accepts any legal one.
- **Bot API** (`arena/sdk.py`): a bot package is a folder with `bot.py` that defines
  `make_bot(seed: int, info: GameInfo)`. It returns an object with `choose(obs: Observation) -> Move`.
  `GameInfo` holds the seat, the player count, the length and the limits. It never holds opponent
  identities. The same bot also runs in process through `arena.inprocess.as_agent(...)`, so the GUI and
  the existing tournament can use it as an ordinary `Agent`.
- **Existing agents** run in the sandbox unchanged through `arena/bots/agent_bot.py`, which wraps any
  `Agent`. Random, heuristic, evolved and all the style baselines are seated exactly like competitors.

### Sandbox enforcement (Windows, no admin rights needed, all tested by attack bots)

| threat | enforcement |
|---|---|
| read the referee's memory (real state, seeds) | Bots run at **Low integrity** (a low-labelled interpreter copy). The OS refuses a low process read access to the medium-integrity referee. |
| read an opponent bot's memory (its card, its plans) | Each bot process is created **suspended** and labelled Medium (no-read-up, no-write-up) **before it runs any code**. Peers at Low cannot open it. The referee can. |
| tamper with the engine, results, archives or workspaces | A Low process cannot write any medium-labelled file, which covers the whole user profile. |
| read evaluation secrets or sealed workspaces | Seeds exist only in the referee's memory. Workspaces are encrypted while sealed (section 5). |
| use more CPU, memory or processes | A Windows **job object** per bot: hard memory cap, CPU hard cap of one logical core, at most one process (no subprocess or multiprocessing), killed with the referee. |
| take too long | Wall-clock limit per decision and a per-game time bank. CPU used between decisions (pondering) is charged to the bank as well. A timeout plays a fallback move and counts a strike. Three strikes forfeit the rest of the game to the fallback policy. |
| illegal or malformed move | Strict decoding and `engine.step`. An illegal or malformed move plays the fallback and counts a strike. |
| collude with a copy of itself | Lineups never seat two bots from the same lineage (A-versions or B-versions) in one game. |
| learn the seed from the deal | Evaluation seeds are 64-bit values from `secrets`, generated after submissions freeze. Bot seeds are derived through SHA-256, so they reveal nothing about the game seed. |
| identify opponents | Observations carry no program names. Seat order is rotated. Final tournament names are blind. |

## 3. Information classification

| information | rules | to bots | how |
|---|---|---|---|
| own scoring card, cash, loans, bluff cards, boards | private (own) | yes | `view` |
| boards: factories, warehouses, lots and prices, reserve tokens | public | yes | `view` |
| ships, location, cargo | public | yes | `view` |
| Container Island holdings, Bank holdings, Bank lots, Bank auctions (open bids) | public | yes | `view` |
| supply: containers, factories, warehouses, loan cards | public | yes | `view` |
| turn, current player, pending decision, turn stage | public | yes | `view` |
| move history, public events, revealed bids | public | yes | `history` |
| who has placed a sealed bid | public | yes | `view.sealed_bidders`, history |
| opponents' cash and loans | cash is secret in hand, but every cash flow is public | yes, as an exact inference | A tracker that rebuilds every player's cash and loans from the history alone matches the view at every decision (test). |
| opponents' scoring cards | secret | **no** | blanked, byte-identical observations under any deal |
| unused scoring cards (3 to 4 players) | secret | **no** | `unseen_cards()` lists all candidates |
| unrevealed sealed bids, the loans behind them, bluff-card use | secret | **no** | withdrawn, byte-identical observations under any bid |
| game seed, RNG state | n/a | **no** | not in the state, seeds secret and 64-bit |
| future random events | none exist after setup | n/a | the engine is deterministic |
| opponent identity | not a game fact | **no** | not sent |
| inferable: opponents' cards (from deliveries, bids, purchases), likely bids | inferable | bots may infer | allowed and encouraged |

One conservative choice: a loan taken to fund a sealed bid is hidden until the reveal. At a real table,
taking the loan card would be visible a moment earlier. The engine folds the loan into the sealed bid,
so showing it would leak part of the bid. It becomes public at the reveal.

## 4. Resources (measured 2026-12-22)

- **Machine.** Intel i5-8365U: 4 cores / 8 threads, 1.6 GHz base. 15.8 GB RAM, about 5 GB free with the
  user's apps open. Intel UHD 620: **no usable GPU** (no CUDA). 49 GB free disk. **On battery
  (75%) at the start.**
- **Reserved for the user and the system.** Logical CPUs 0 to 1 (physical core 0), 3 GB RAM.
- **Training jobs.** Run through `python -m harbor_sim.arena.train_run --who X -- <command>`. Each job runs in a job object pinned to
  logical CPUs 2 to 7 (6 threads), with a 4 GB memory cap and a 64-process cap. Run time is measured with
  `QueryUnbiasedInterruptTime`, so machine sleep is never charged. The budget is charged only while a
  job runs. When the budget is spent, the job is killed. Jobs must checkpoint to survive that.
- **Ad-hoc runs outside the runner** (tests, quick checks) are limited to 180 CPU-seconds per process.
  A watchdog (`arena/watchdog.py`) kills longer ones and logs a violation.
- **Battery guard.** No training job starts below 25% battery while discharging. If the battery runs low,
  Windows hibernates. Hibernated time is not charged (unbiased clock), and everything resumes on wake.
- **Sequential development.** Developers work one at a time, in alternating order (A first in odd rounds,
  B first in even rounds). Each training job gets identical, uncontended hardware. Laptop turbo and
  thermals make concurrent runs unequal, so this is fairer as well as more secure.

## 5. Isolation between developers

What can be enforced without admin rights:

- **Sealing.** While developer X works, the other workspace and every archived submission are sealed.
  Each file is encrypted (SHA-256 counter-mode keystream plus an HMAC-SHA256 tag) and the plaintext is
  deleted. The key exists only in the orchestrator's session. An unsealed workspace is verified by its
  tags, so tampering is detected.
- **Frozen submissions** are copied into the archive with a SHA-256 manifest. The orchestrator keeps the
  hashes, and evaluation verifies them before every tournament. The engine snapshot used for evaluation
  (`runs/competition/engine/`) is hash-pinned the same way. Changes to the developers' copy of `harbor_sim/`
  have no effect on evaluation.
- **Evaluation seeds and withheld opponents** are generated inside the tournament process with `secrets`
  after freezing, and written out only in the results. There is nothing to find beforehand.
- **Audit.** After every development window, `arena/audit.py` scans every tool
  call the developer made (its transcript): paths, commands and patterns. It looks for any access to the
  other workspace, archives, the orchestrator area, Claude's transcript folder (`~/.claude`) or the
  vault, and for runs that bypassed the runner. Any hit is investigated, and if confirmed, that round's
  submission is disqualified.

Known limit, stated plainly: the developer agents' own tools run as the same Windows user, and the
running Claude session cannot load per-agent tool hooks. So a determined agent *could* read Claude's own
transcript files. That access is detectable (the audit) but not preventable without separate OS accounts
or VMs. All result-determining paths (the bots during evaluation, seeds, engine, results) are prevented,
not just detected.

## 6. Competition schedule

- **Rounds.** 5, extendable to 10 if the best bot still improves significantly: it beats the previous
  round's champion in a paired comparison, p < 0.05, in one of the last two rounds.
- **Budgets are ceilings, not targets** (user, 2026-12-22). The time is allowed because training can be
  slow, but tokens are limited. Developers should:
  - spend effort on compute (unattended training runs), not on long agent sessions,
  - start a training job and wait for it, without polling,
  - stop and freeze as soon as the next idea is not worth its cost.

  A developer who finishes early loses nothing. Unused budget does not carry over.
- **Each round.**
  1. Developer X's window. The agent session is capped at about 3.5 h, with a **training budget of at
     most 2.0 h** of runner time (6 logical CPUs). The developer keeps a working `bot.py` at all times.
  2. Freeze X: copy, hash, static scan, smoke test (20 sandboxed games, no strikes allowed), seal.
  3. The same for the other developer.
  4. Official evaluation, with its own budget of at most 75 min, on fresh secret seeds.
  5. Report: `runs/competition/reports/round_N.md`, the same for both developers. It includes sanitized logs
     of selected games, which are finished games, so the cards are revealed.
- **Code sharing.** Independent through round 3. From round 4 (announced in the round 3 report), each
  developer gets read-only copies of the other's frozen submissions from earlier rounds. Never unfinished
  work.
- **Final.** A blind tournament: both final submissions, each side's nominated best historical version,
  the champion archive and baselines, plus withheld opponents generated at that time. About 3 h.
- **Estimated runtime.** At most about 4 to 8 h per round (development dominates), so at most about
  25 to 40 h for 5 rounds. Early stopping should cut this well down. About 2 to 4 h per round is expected.
  The battery guard can pause it. Every step checkpoints and can resume.

## 7. Evaluation methodology

- **Time control** (identical for all bots, including baselines): **1.0 s hard limit per decision**, a
  **20 s bank per game**, one logical core, 512 MB. That is responsive enough for human play.
  Initialisation gets a separate 15 s.
- **Duplicate seat-rotation blocks.** One secret seed plus one lineup is played in all n cyclic seat
  rotations. Seat and deal luck cancel within the block.
- **Paired comparisons.** To compare two versions of the same lineage (for example A5 against A4), each is
  seated in the same blocks: same seeds, same opponents, same seat. We report the paired difference.
  Lineages are never seated together, so versions are compared through paired blocks, not head to head.
- **Opponent pool** (all are sandboxed `HeuristicAgent` presets unless noted, styles are verified by
  behaviour counters):
  - random,
  - heuristic default, evolved 4p, 3p and 5p,
  - industrial specialist (produces and builds factories),
  - wholesale specialist (buys factory goods, many warehouses),
  - shipping specialist (full ships, island-focused),
  - Off-Shore Bank specialist,
  - price-aggressive (undercuts at $1 and $3),
  - conservative (cash reserve, no loans, low bids),
  - opportunistic (high bids, takes leads),
  - unpredictable (parameters re-drawn every game, 10% random moves).
  The **withheld set** is new random presets drawn inside the final tournament, so no one has seen them.
- **Formats per round.**
  - 4 players: 50% of blocks. 3 players: 25%. 5 players: 25%.
  - **Head to head:** A and B plus pool opponents.
  - **Field:** A or B alone against pool opponents.
  - **History:** the current version against the other lineage's previous versions and the champion
    archive.
- **Metrics.**
  - Win share per seat-game (a shared win is split), against the fair share 1/n.
  - Mean margin over the best other player, and mean score.
  - Stall rate (a stalled game counts as a loss for every seat).
  - All of these with 95% CIs.
  - An overall Bradley-Terry rating from the pairwise finish order of every game.
  - Breakdowns by opponent type, player count and seat.
  - Decision latency (mean, p95, max), strikes, and peak memory.
- **Sample size.** Set from measured speed so that a win-share CI half-width is about ±0.04 per main
  comparison: about 400 to 600 seat-games per bot per round. The exact numbers are fixed in each report.
- **Robustness rule.** A bot that beats its rival but falls below fair share against the unseen or style
  pool is not counted as improved. The champion archive keeps any version that is best on any one axis:
  overall rating, field, head to head, or unseen.

## 8. Quality bar (acceptance criteria for a submission)

- It passes the smoke test with no strikes. Its p95 decision latency is under 0.5 s and it never exceeds
  the bank. Peak memory is under 512 MB.
- `NOTES.md`:
  - the approach,
  - what changed since the last version,
  - **evidence** (the developer's own reproducible benchmarks, with seeds and commands, against the
    baselines and its own previous version),
  - ablations for major components,
  - analysis of lost games,
  - known weaknesses.
- Dependencies: the standard library and numpy only, unless the orchestrator grants another library to
  **both** sides before a round. No network access or external APIs at run time.

## 9. Integration

The winner (or a merge of the strongest components) becomes `harbor_sim/agents/<name>`, wrapped as an
`Agent` through `arena.inprocess`, and selectable in the GUI. No engine change. Its documentation covers
the dependencies, the training commands and how to reproduce the result.

## Phase 0 validation (2026-12-22)

| # | requirement | evidence |
|---|---|---|
| 1 | existing tests still pass | Full suite **393 passed**: 359 existing tests, unchanged, plus 34 new arena tests (`tests/test_arena.py`). Tool tests: 7 more (`tests/test_arena_tools.py`). No engine file was changed. |
| 2 | all legitimate information is reachable | The view equals the real state with only opponents' cards blanked, whenever no sealed bid is pending. The history is complete and in order: every move, every event visible to the seat. The SDK's legal moves equal the referee's, for 3 pricing policies at 3 player counts. |
| 3 | deliberate attempts to reach hidden information fail | An attack bot in the sandbox tried 7 things, and every one was BLOCKED: reading the referee's memory, finding or reading peer bots (it tried every PID), writing into the repo, the home folder or a temp folder, reading a protected folder, spawning a process, allocating 1 GB, and finding secrets in its environment. |
| 4 | identical observations under different hidden states | The pickled observation bytes are identical when opponents' cards are redealt (over 30 states) and when opponents' sealed bids differ, including loan-funded ones (at least 15 bidding rounds). Separately, a tracker rebuilds every player's cash and loans from the history alone and matches the view at every decision (over 500 checks), so showing cash reveals nothing that perfect memory wouldn't. |
| 5 | legal moves submit and validate | Every legal move in sampled games round-trips through the JSON codec. 17 malformed payloads are refused. Illegal, garbage, crashing, erroring, slow and pondering bots each get the right strike, timeout or forfeit, and the game continues every time. |
| 6 | speed | 4p heuristic game: plain `play_game` 0.26 s, arena in process 0.30 s, arena sandboxed 1.20 s. Building and pickling an observation costs 236 µs on average (368 µs p95). The sandbox cost is about 1 s per game, mostly process start-up. It is small next to any bot that actually thinks. A sandboxed 56-game pilot tournament took 49 s with 5 workers. |

Engine snapshot digest (SHA-256 of its manifest): `143b32a2015dccaf2c6be0b28b4444c5ced08af81732a43a62bebdf14091b580`.

## Approval

Approved by the orchestrator on 2026-12-22, under the authority the user delegated, after the Phase 0
validation above. Two refinements to the original request:
- Developers work in sequence, with the inactive work sealed. That gives each training job identical,
  uncontended hardware.
- Field results are paired duplicate blocks, so versions are compared on identical seeds and opponents
  instead of by seating one lineage twice.

The developer-agent isolation limit in section 5 is accepted and covered by the audit.
