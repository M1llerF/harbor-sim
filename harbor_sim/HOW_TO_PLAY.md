# Harbor Sim: how to play

## Starting the window
From the folder that contains `harbor_sim/`:

```
python -m harbor_sim.gui                  # setup dialog, then play
python -m harbor_sim.gui --demo           # watch 4 heuristic bots play a whole game
python -m harbor_sim.gui --demo --players 5 --seed 3 --auto-close
```

In the setup dialog you pick:
- 3 to 5 players and the game length (short, standard or extended: more containers per colour means a longer game);
- your seat, or "None" to watch the bots;
- a bot for every other seat:
  - **Heuristic (default)**: the hand-tuned rule-based bot.
  - **Evolved**: the same bot with the parameters found by the strategy search. It is only offered when `harbor_sim/runs/best_params.json` (or a `runs/*/best_params.json`) exists. The dialog says which file it loaded.
  - **Random**: picks a random legal move.
- a seed, to replay the same deal. Leave it blank for a random one.

Who goes first is drawn at random.

## The window
**The table (left)** is drawn from photos of the real components. It scales to the window; if the window is small, scroll it (mouse wheel for up and down).
- **Your board** is the large one at the bottom left; opponents' boards are in the top row, in turn order from left to right. On every board:
  - the name plate (top left) shows the player's cash and loans. The player whose decision is pending has a yellow plate and a yellow border;
  - the **factory track** (left column) holds the factories built, the **warehouse track** (right column) the warehouses;
  - the **harbor store**: the five lots across the middle, priced $6 to $2 (the price labels are printed upside down, for the player opposite);
  - the **factory store**: the four lots along the bottom, priced $4 to $1;
  - the quay along the top edge is the **harbor dock**, where opponents' ships moor to buy from this harbor.
- **The open sea** is the strip above your board: ships at sea, with their cargo in the hold.
- **The supply** (to its right): one container per colour, one factory per colour and a warehouse, each with the number left. The game ends when 2 container colours run out.
- **The Off-Shore Bank island** (middle):
  - the three container lots I, II and III along the top;
  - the three cash lots, the round markers $ at the bottom, with the cash on each;
  - one hexagon per player colour: that player's **Bank holding area** (containers won at the Bank);
  - ships at the Bank moor in the strip under the island.
  A lot under auction carries the gold auction token and a line such as "Teal bids $5".
- **Container Island** (right): one hexagon per player colour holds that player's **island** containers, which score at the end. Ships delivering there moor in the strip under it.
- **Bank bid trays** (under your board): the containers bid on a cash lot, from factory stock on the left and harbor stock on the right.
- **In hand** (bottom left): containers you must place, shown only while you reshelve or place containers in the Bank.
- During a delivery, each player who has handed in a sealed bid gets a blue bid marker under their name plate. Amounts appear ("bid $5") only once the bids are revealed. Your own bid is always shown to you.

**The side panel (right).**
- **Status line**: whose decision is pending and what kind. The same line sits on the table, above your board.
- **Bot delay slider** (0 to 2 s per bot move; bot moves are animated within that time, and 0 shows them at once), **Pause/Resume** and **New game...**.
- **Your scoring card**: what each colour on your island is worth. Opponents' cards stay hidden until the final score table.
- **Your move**: what your move adds up to so far and what it costs, **Confirm**, **Undo** and **Clear**, the controls for moves that are not about pieces, and a red line that says why something was refused.
- **Game log**: every move in plain English, bots' moves included. Opponents' delivery bids show as "places a sealed bid" until the round's bids are revealed.

## Making moves
You make a move by moving the pieces, as at a real table, and then pressing **Confirm**.
- **Drag** a piece with the left mouse button. While you hold it, every place that would take it is outlined in yellow. Drop it on one of them.
  - If the drop fits your move, the piece snaps into place and the table shows your move as it stands, with the cash already paid.
  - If not, the piece slides back and the red line says why, for example "not enough cash" or "you cannot take from that factory lot".
- One move can take several drags, for example a Produce that fills two lots, or sailing to a harbor and buying from it.
- The panel names the move your drags make and its cost. **Confirm** sends it to the rules engine, which has the final word; if it refuses, the reason is shown and your drags stay so you can fix them. **Undo** takes back the last drag or control, **Clear** all of them.

What to drag:
- **Produce**: drag containers of your factories' colours from the supply onto your factory lots, at the price you want each to sell for. The $1 wage is paid on the first one. You must make one container per factory if you have room. To reprice the rest of the stock in the same action, drag your stored containers between your factory lots.
- **Reprice**: drag your containers between the lots of one store (factory or harbor).
- **Build a factory or a warehouse**: drag a factory of a new colour, or a warehouse, from the supply onto your factory track or warehouse track.
- **Buy from a factory**: drag containers from an opponent's factory lots onto your harbor lots, at the price you will sell them for. You may also move your harbor containers between lots in the same action.
- **Sail**: drag your ship to an opponent's harbor dock, the Bank docks, the Container Island docks, or back to the open sea.
  - Docked at a harbor, drag containers from that harbor's lots onto your ship to buy them. This can be done in the same action as sailing there.
  - Docked at the Bank, drag containers from your holding hexagon onto your ship to load them.
  - Sailing to Container Island delivers your cargo and starts the bidding.
- **Bid containers at the Bank** (for a cash lot): drag containers from your lots onto the Bank bid trays. To open a new auction, also pick the lot under **Bank lot to open**.
- **Reshelve**: drag the containers in hand back onto your lots (factory containers to the factory store, harbor containers to the harbor store).
- **Place in the Bank**: drag the containers in hand onto the Bank's container lots, one lot after another from the lowest.
- **Seize**: drag the containers to seize from the player who could not pay onto the Bank's container lots.

The controls in the panel are made from the moves the rules allow right now:
- **End turn**, **Take a $10 loan**, **Repay a loan**, **Accept the bid of** (a player) and **Buy the cargo out** play at once.
- **Cash bid at the Bank** (for a container lot), **Sealed bid** and **Loans to take for the bid**: enter the amount, press **Set**, then **Confirm**.
- **Bank lot to open**: which lot a new Bank auction is for.
- **Produce (no room for new containers)**: produce when your storage is full.

## The rules as implemented
Your aim is the most money at the end. Your total is cash, plus island points, plus leftovers, minus $11 per unpaid loan.

**Start.** Each player has:
- $20;
- one factory of a random colour, with one container on its $2 lot;
- one warehouse;
- a ship at sea;
- a secret scoring card.

The Bank's container lots start with 2, 1 and 0 containers, and its cash lots hold $1, $2 and $3.

**Your turn.**
1. Pay $1 interest for each loan you hold. If you are short of cash, a loan is taken for you if one is available. If you still can't pay, the player on your right seizes containers from you, in this order: island, ship, Bank holding area, harbor store, factory store.
2. If you lead a Bank auction, you win it now. You can't call the Bank on a turn you win an auction.
3. Take 2 actions. Taking a loan ($10, at most 2 loans), repaying a loan ($10) and ending the turn are free. The turn ends by itself after your second action unless you could still repay a loan.

**Actions.** You may take the same action twice, except Produce and calling the Bank, which are once per turn.
- **Build a factory** of a colour you don't have yet. Your 2nd, 3rd and 4th factories cost $6, $9 and $12, and each holds 2 containers.
- **Build a warehouse.** Your 2nd to 5th warehouses cost $4, $5, $6 and $7, and each holds 1 harbor container.
- **Produce.** Pay a $1 wage to the player on your right. Each factory makes one container of its colour, as many as your storage allows; you can't make fewer than that. Then reprice your factory store ($1 to $4).
- **Buy from a factory.** Buy containers from an opponent's factory store at their prices, the money going to them. The containers go into your harbor store, and you reprice it ($2 to $6).
- **Move your ship.** From sea, sail to one of these:
  - an opponent's harbor, where you can buy at once from their harbor store at their prices into your ship (5 spaces);
  - the Offshore Bank, where you can load at once from your Bank holding area;
  - the island, to deliver your cargo. This is not allowed with an empty ship.

  A docked ship can buy or load again as an action, or sail back to sea.
- **Reprice** one of your stores.
- **Call the Bank**, which can't be done once the game end is triggered:
  - open an auction on a container lot (bid cash) or on a cash lot (bid containers from your stores, which are reserved);
  - or outbid the current leader with a bigger bid. The outbid player gets their bid back; containers are reshelved.

  There is 1 auction token at 3–4 players and 2 at 5, and only one auction can run on each lot type. The leader wins at the start of their next turn:
  - a container lot sends its containers to the winner's Bank holding area, and the cash bid goes into the Bank's cash lots;
  - a cash lot pays its cash to the winner, who places the bid containers onto the Bank's container lots.

**Delivery.** When you reach the island, every opponent hands in a sealed bid, paid at once. Bidders may borrow for it.
- If the top bids tie, the tied players bid again in a runoff, adding to their bid.
- You then choose one of two outcomes:
  - **accept** a top bid: that player puts the cargo on their island, and you receive double the bid (the Bank matches it);
  - **buy out**: pay the top bid to the Bank and put the cargo on your own island.
- Every losing bid is refunded.
- Delivering ends your turn.

**Game end.** When 2 container colours are used up in the supply, the game ends after that turn, and any open Bank auctions are won by their leaders. You may not produce in a way that ends the game on a turn when you called the Bank.

**Scoring.**
- **Island.** Your card lists the colours with the values $10, $10/$5, $6, $4 and $2.
  - The second colour is worth $10 only if your island has all five colours, and $5 otherwise.
  - Your most common island colour scores nothing. If several colours tie for most common, the one dropped is the $10/$5 colour if it is among them, otherwise the cheapest of them.
- **Leftovers.** $3 per container on your ship or in your Bank holding area, and $2 per container in your harbor store. Factory stock is worth nothing.
- **Loans.** Each loan still held costs $11.
- **Ties.** The tie-break is the most factory stock.

**Interpretations.** These are recorded in `ROADMAP.md`. Scoring cards D and E are inferred from the colour cycle of the others. Bluff cards exist but are never used, because sealed bids are simply hidden.
