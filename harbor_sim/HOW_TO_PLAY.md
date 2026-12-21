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
**Table (left).** Scroll it with the mouse wheel. It shows:
- **Offshore Bank**: three container lots and three cash lots. A lot with an auction on it has a border in the leading player's colour and a "... leads" line. The box also shows how many auction tokens are left.
- **Supply**: containers and factories left in each colour, warehouses, loan cards, and how many colours are used up. The game ends when 2 colours are used up.
- **Delivery line**: shown while a cargo is being auctioned. It lists the bids revealed so far and who has handed in a sealed bid.
- **One board per player**:
  - name, cash and loans;
  - factories (coloured blocks with a chimney), the next factory's cost, and stock used / capacity;
  - the factory store: lots priced $1 to $4, with the containers for sale on each;
  - warehouses, and the harbor store: lots priced $2 to $6;
  - the ship (a hull in the player's colour), its cargo and where it is;
  - the containers on that player's island and in its Bank holding area.

  Your own board has a cream background. The player whose decision is pending has a thick border and a "to move" tag.

**Side panel (right).**
- **Status line**: whose decision is pending and what kind.
- **Bot delay slider** (0 to 2 s per bot move), **Pause/Resume**, and **New game**.
- **Your scoring card**: what each colour on your island is worth. Opponents' cards stay hidden until the final score table. When you watch the bots, every card is shown on its board.
- **Your move**: action buttons, editors, a move list, and a red line that shows why a move was refused.
- **Game log**: every move in plain English, bots' moves included. Opponents' delivery bids show as "places a sealed bid" until the round's bids are revealed.

## Making moves
When the decision is yours, the panel shows one button per kind of move you can make. The number on a button is how many choices it holds. Click a button to list those choices, then double-click one or press **Play selected move**. End turn, Take loan and Repay loan play at once.

The list offers a sensible shortlist: one price per colour, and purchases that take the cheapest containers first. For anything else, use the editors. Each builds exactly the move you describe and sends it to the rules engine. If the move is illegal, the editor stays open and shows the engine's reason.
- **Produce...**: if your storage can't take one container from every factory, choose which new containers to make. Then set a price for every container in your factory store.
- **Reprice...**: pick the factory or harbor store and set a new price for each container.
- **Buy from factory...**: pick an opponent and how many containers to take from each of their lots. Then price your whole harbor store, including the containers you just bought.
- **Buy from harbor...**: if you are docked at a harbor, buy from it. If you are at sea, this sails there and buys in one action. Pick how many to take from each lot.
- **Bank bid...**: open an auction on a lot or outbid the leader:
  - container lots are bid for in cash;
  - cash lots are bid for with your own containers, taken from your factory and harbor stores.
- **Delivery bid...**: your sealed bid, plus how many loans (0 to 2) to take to fund it.
- **Reshelve...**: after you are outbid at the Bank, your bid containers come back to you. Price them, along with the rest of the stock.

Other decisions are made from the list:
- accepting a bid or buying out a cargo;
- placing containers on the Bank's lots;
- choosing which containers to seize from a player who can't pay interest.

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
