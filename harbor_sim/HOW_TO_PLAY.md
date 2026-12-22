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
**The table** is drawn from photos of the real components and laid out like a real table. It is centred in the window and drawn as large as the window allows. If the window is very small, scroll it (mouse wheel for up and down).
- **Your board** is the large one at the bottom. The opponents sit around the table in turn order, clockwise from your left, each board turned to face the islands: at 3 and 4 players one on each side, high up beside the islands, and one across the table; at 5 players two across. On every board:
  - the name plate (top left) shows the player's cash and loans. The player whose decision is pending has a yellow plate;
  - the **factory track** (left column) holds the factories built, the **warehouse track** (right column) the warehouses;
  - the **harbor store**: the five lots across the middle, priced $6 to $2;
  - the **factory store**: the four lots along the bottom, priced $4 to $1;
  - the four notches along the top edge are the **harbor dock**, where opponents' ships moor nose-in to buy from this harbor.
- **The two islands** sit in the middle, with a channel between them where docked ships lie:
  - **Container Island** (left): one hexagon per player colour holds that player's **island** containers, which score at the end. Ships delivering there moor in the bay on its left.
  - **The Off-Shore Bank** (right):
    - the three container lots I, II and III along the top;
    - the three cash lots, the round "$" markers at the bottom, with the cash on each;
    - one hexagon per player colour: that player's **Bank holding area**;
    - ships moor in the bay on its right.
  - The unused **auction tokens** rest right beside the Bank's container lots. A lot under auction carries a token and a line such as "Teal bids $5"; for a cash lot the line sits above the **Bank bid trays** ("Bid: factory", "Bid: harbor"), right of the Bank's foot, which show the containers bid.
- **The open sea** is all the water around the islands. Each player's ship at sea has its spot near their board.
- **The supply** (left of your board): one container per colour, one factory per colour and a warehouse, each with the number left. The game ends when 2 container colours run out.
- **Trays** beside your board appear while an action needs them: "New: for your factory" (made by Produce), "For your harbor" and "Bought" (a Factory Purchase), and "In hand" on the left (containers to reshelve or to place in the Bank). An opponent's "In hand" tray appears beside their board.
- **The player-aid card** sits under your board, with **your scoring card** to its left and **the actions used this turn** ("1 of 2 used") to its right. Opponents' scoring cards stay hidden until the final score table.
- During a delivery, each player who has handed in a sealed bid gets a blue bid marker under their name plate. Amounts appear ("bid $5") only once the bids are revealed. Your own bid is always shown to you.
- The window title shows the seed, the turn, the moves played, the loan cards and the auction tokens left.

The two bottom corners of the table hold the panels, so the table can use the whole window:
- **Your move** (bottom right, right of your board):
  - the status line: whose decision is pending and what kind;
  - the current step of the action you are taking, with its options (numbered buttons, or a number box with **Set**), **Done**, **Back** and **Cancel**;
  - how many containers are selected, and what they cost ("3 selected ($8)");
  - **Undo** and **End turn (E)**;
  - a red line that says why something was refused;
  - at the bottom, the keys that work in the current step.
- **Game log** (bottom left, left of the supply): every move in plain English, bots' moves included. Opponents' delivery bids show as "places a sealed bid" until the round's bids are revealed. Under it are the **bot delay** slider (0 to 2 s per bot move; bot moves are animated within that time, and 0 shows them at once), **Pause/Resume** and **New game...**.

## Making moves
### Guided actions
Every action follows its steps on the player-aid card. The automatic parts happen by themselves: Produce pays the $1 wage and makes the containers; a Factory Purchase moves what you bought to your harbor tray. You make only the real choices: what to build, where to sail, which seller, which lot, prices, how much to bid. You can never drop a container just anywhere: while you hold a piece, only the places that the current step allows light up.

While an action runs, the places it involves are outlined with a dashed yellow line, and the panel shows its current step. **Done** finishes a step that places containers: anything still in a tray goes to the price the default pricing gives its colour. **Back** takes back your last choice or placement within the action; **Cancel** drops the action.

### Four ways to act
The card, the board, drags and the keyboard (next section) all do the same thing: they choose an action and fill in its steps. Mix them freely.
1. **Click the card.** Click a panel on the player-aid card under your board to start that action.
   - Panels you cannot use now are dimmed. Hover over one to see why, for example "once per turn", "can't afford" or "your ship is not docked at an opponent's harbor".
   - The Build panel has two halves: line A builds a factory (a menu lists the colours you can build, with their cost) and line B a warehouse.
   - **Free actions**: the "Request Loan" line takes a $10 loan, the "Repay Loan" line repays one.
   - The anchor boxes: **Container Island** sails there to deliver, **Off-Shore Bank** loads from your holding area when your ship is at the Bank, and **Opponent's Harbor** sails to an opponent's harbor (a menu if there are several).
   - The red **END TURN** button in the card's empty strip ends your turn.
   - The TURN STEPS banner outlines the current stage: paying loan interest, winning a Bank auction, or taking your 2 actions.
2. **Click the board.** Click a place on the table for a small menu of what you can do there. If there is only one thing, it starts at once. Examples:
   - your factory track: build each factory colour you can, with its cost; your warehouse track: build a warehouse;
   - an opponent's factory lots: buy from that player;
   - a dock (an opponent's harbor, a bay of either island) or the open sea: sail there;
   - a Bank lot: call the Bank on it (open it, or outbid);
   - your own lots: Produce, or Reprice that store.

   Inside an action you can also **click to place**: click a container (in a tray, or on your lots), then click the place where it goes. The places it may go light up while it is selected. Click it again to let go.
3. **Drag pieces**, as at a real table. While you hold a piece, every place that would take it is outlined in yellow. Drop it on one of them; if the drop doesn't fit, the piece slides back and the red line says why. A drag can also start an action:
   - your ship onto a dock or the open sea: Sail;
   - a factory or a warehouse from the supply onto your track: Build;
   - an auction token onto a Bank lot: Call Bank on it;
   - a container from an opponent's factory lot into your "Bought" tray: buy from that player;
   - a container between your own lots: Produce (when you have not produced this turn) or Reprice.

### Moving several containers at once
Select several containers, then move them all with one gesture. The selected ones have a cyan frame, and the panel says how many ("3 selected").
- **Ctrl+click** a container to add it to the selection or take it out. **Shift+click** selects the run from the last one you clicked.
- **Draw a box**: press on empty table (not on a piece) and drag. The movable containers inside the box are selected (with Ctrl held, added).
- **Drag** any selected container, and the whole selection goes with it. Or **click a place**, and they all go there.
- In a picking step (buying, loading, putting containers onto a Bank bid) the selection *is* the pick: **Done** or Enter takes them.
- A group move is one step: **Back** or Backspace takes it all back. If any container of the group can't go (no room, not enough cash), none of them moves, and the red line says why.

## The keyboard
You can play a whole game without the mouse. The keys follow the action that is running; the bottom of the **Your move** panel lists the ones that work now.

| Key | What it does |
|---|---|
| **B P F H S R C L** | Start an action: Build, Produce, Factory purchase, Harbor purchase, Sail, Reprice, Call Bank, Load from the Bank |
| **E** | End turn (Enter confirms in the dialog) |
| **+** / **−** | Take a loan / repay one |
| **1**–**9** | In a list of options: choose that option. When placing on your lots: the **price**, $1–$4 in the factory, $2–$6 in the harbor; the selected containers (or the highlighted one) go onto that lot. A price you can't use is refused, with the prices you can use. For an amount (a bid): type it |
| **↑ ↓** | In a list: move the highlight. For an amount: one more or less. When placing: the previous or next place |
| **← →** | When placing: the previous or next container in the same place |
| **Tab** / **Shift+Tab** | Next or previous option, or place |
| **Space** | Select the highlighted container, or let it go |
| **Shift+← →** | Add the next container to the selection |
| **Ctrl+A** | Select everything in the highlighted place; press again for everything that can move |
| **Enter** | Choose the highlighted option, set the amount, take the selection in a picking step, or **Done** |
| **Backspace** | Take back the last choice or placement (a group move counts as one); with no action running, **Undo** |
| **Esc** | Clear the selection; else cancel the action |

The highlighted container has a white frame; the selected ones a cyan frame. While you price containers, each lot you can use shows its price, and in a list the highlighted option's places are outlined in white.

**An example turn.** Produce with three factories, then buy from an opponent:
1. **P**: the new containers wait in the tray. Press **1**, **2**, **3** to put them on your $1, $2 and $3 lots, one by one (or **Ctrl+A**, **2** to put them all at $2). **Enter** finishes.
2. **F**: the list of sellers; **Enter** chooses the first. **Ctrl+A** twice selects everything they sell ("3 selected ($8)"); **Enter** buys it.
3. The containers are in your harbor tray: press **5**, **5**, **6** to price them; **Enter**.
4. That was your second action: the confirm dialog opens. **Enter** confirms.

A delivery bid takes the amount and two Enters: for example **3**, **Enter** (the bid), **Enter** (no loans).


### Your turn is undoable until you confirm it
Each action is played as soon as its last step is done, and the table shows it. But nothing is final yet: **Undo** cancels the running action, or else takes back your latest action exactly, with its log lines.

You confirm your turn in a dialog that lists the turn's actions and says why it must be confirmed now:
- **End turn** always asks.
- So does the end of your turn after your second action (the turn goes on instead while you could still repay a loan).
- So does any action that hands a decision to another player: a delivery (it starts the bidding), or a Bank outbid that sends someone's containers back.

The dialog offers **Confirm**, **Undo last** (takes back the latest action; closing the dialog does the same) and, when the latest action had steps, **Back**, which reopens it at its last step so you can change a choice or a placement. The bots wait until you confirm.

Answers to other players' decisions are single actions that open by themselves in the panel: a sealed delivery bid (enter the amount, press **Set**, then choose the loans or press **Done**), accepting a bid or buying the cargo out, reshelving outbid containers, placing won containers in the Bank, and seizing. They count as soon as they are complete.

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
