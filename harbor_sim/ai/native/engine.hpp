// The Container rules on a flat, copyable state. The Python engine is the authority: this port exists
// only for speed, and tests/test_ai_native.py replays Python games through it move by move.
// It assumes legal moves (the generator makes only legal ones, and Python checks the move we return again).
#pragma once
#include <cstdint>
#include <cstring>
#include <algorithm>

constexpr int NC = 5, MAXP = 5, LOTS = 3, SHIP_CAP = 5, MAX_FAC = 4, MAX_WH = 5;
constexpr int FP = 4, HP = 5;           // number of factory / harbor prices
constexpr int LOAN = 10, MAX_LOANS = 2, LOAN_PENALTY = 11, WAGE = 1, ACTIONS = 2;
constexpr int FAC_COST[5] = {0, 6, 9, 12, -1}, WH_COST[6] = {0, 4, 5, 6, 7, -1};
inline int fprice(int i) { return i + 1; }
inline int hprice(int i) { return i + 2; }

enum Loc : uint8_t { OCEAN, ISLAND, BANK, HARBOR };
enum Pend : uint8_t { P_NONE, P_ACTION, P_BID, P_RUNOFF, P_OUTCOME, P_RESHELVE, P_PLACE, P_SEIZE };
enum Stage : uint8_t { S_INTEREST, S_AUCTION, S_ACTIONS };
enum MoveType : uint8_t { M_BUILD_F, M_BUILD_W, M_PRODUCE, M_FBUY, M_HBUY, M_LOAD, M_SAIL, M_REPRICE, M_START,
                          M_RAISE, M_LOAN, M_REPAY, M_END, M_BID, M_ACCEPT, M_BUYOUT, M_RESHELVE, M_PLACE, M_SEIZE };

extern uint8_t CARDS[5][NC];            // CARDS[card][row] = colour, rows are worth 10, 10/5, 6, 4, 2

// The layout is shared with ai/bridge.py. Short names: fac = factory colours as bits, nfac = factories,
// wh = warehouses, fd and hd = factory and harbor district by price and colour, fres and hres = their
// reserve tokens, harb = harbor the ship lies in, hold = Bank holding area.
#pragma pack(push, 1)
struct PlayerS {
  int16_t cash;
  uint8_t loans, card, fac, nfac, wh, fres, hres, loc;
  int8_t harb;
  uint8_t fd[FP][NC], hd[HP][NC], cargo[NC], island[NC], hold[NC];
};
struct State {
  PlayerS p[MAXP];
  int16_t cashLot[LOTS], bids[MAXP], sealedAmt[MAXP];
  uint16_t turn;
  uint8_t n, cur, over;
  uint8_t stage, used, produced, called, wonAuction, ended;
  uint8_t supply[NC], supFac[NC], supWh, loanCards, total;
  uint8_t conLot[LOTS][NC], tokens;
  // Bank auctions: [0] is on a container lot (cash bids), [1] on a cash lot (container bids).
  uint8_t aOn[2], aLot[2], aWho[2];
  int16_t aCash;
  uint8_t aF[NC], aH[NC];
  uint8_t dOn, deliverer, runoff, cands, nWait, wait[MAXP], sealed, sealedLoans[MAXP];
  uint8_t pend, actor, victim, count, bagF[NC], bagH[NC];
};
struct Move {
  uint8_t type;
  int8_t a, b, c;                       // their meaning depends on the type, see apply()
  int16_t amt;
  uint8_t loans, bag[NC], g1[5][NC], g2[5][NC];
};
#pragma pack(pop)

inline int sum5(const uint8_t* v) { return v[0] + v[1] + v[2] + v[3] + v[4]; }
// Grids are read flat through byte pointers: indexing one row past its end is undefined behaviour.
inline const uint8_t* flat(const void* grid) { return static_cast<const uint8_t*>(grid); }
inline int gridTotal(const void* g, int rows) { int t = 0; for (int i = 0; i < rows * NC; i++) t += flat(g)[i]; return t; }
inline int fStored(const PlayerS& p) { return gridTotal(p.fd, FP); }
inline int hStored(const PlayerS& p) { return gridTotal(p.hd, HP); }
inline int fSpace(const PlayerS& p) { return 2 * p.nfac - fStored(p) - p.fres; }
inline int hSpace(const PlayerS& p) { return p.wh - hStored(p) - p.hres; }
inline int shipSpace(const PlayerS& p) { return SHIP_CAP - sum5(p.cargo); }
inline bool canLoan(const State& s, int i, int k = 1) { return s.p[i].loans + k <= MAX_LOANS && s.loanCards >= k; }
inline bool canRepay(const State& s, int i) { return s.p[i].loans > 0 && s.p[i].cash >= LOAN; }
inline bool endTriggered(const State& s) { int z = 0; for (int c = 0; c < NC; c++) z += s.supply[c] == 0; return z >= 2; }
inline bool canCallBank(const State& s) { return !(s.called || s.wonAuction || endTriggered(s)); }
inline int auctionSize(const State& s, int kind) { return kind == 0 ? s.aCash : sum5(s.aF) + sum5(s.aH); }

inline int islandValueSlow(int card, const uint8_t* n) {
  int most = 0; bool all = true;
  for (int c = 0; c < NC; c++) { if (n[c] > most) most = n[c]; if (!n[c]) all = false; }
  if (!most) return 0;
  const uint8_t* k = CARDS[card];
  const int v[NC] = {10, all ? 10 : 5, 6, 4, 2};
  int drop = -1;
  if (n[k[1]] == most) drop = 1;
  else for (int r = NC - 1; r >= 0; r--) if (n[k[r]] == most) { drop = r; break; }  // rows 0,2,3,4 fall in value
  int t = 0;
  for (int r = 0; r < NC; r++) if (r != drop) t += v[r] * n[k[r]];
  return t;
}

// Island values by lookup: ISL[card][index of the counts], and their sum over the five cards.
constexpr int ISL_BASE = 9, ISL_SIZE = 59049;
extern int16_t ISL[5][ISL_SIZE], ISL_ALL[ISL_SIZE];
inline int islandIndex(const uint8_t* n) {      // -1 if a colour has more than 8 containers
  if ((n[0] | n[1] | n[2] | n[3] | n[4]) > 7 && std::max({n[0], n[1], n[2], n[3], n[4]}) >= ISL_BASE) return -1;
  return n[0] + 9 * (n[1] + 9 * (n[2] + 9 * (n[3] + 9 * n[4])));
}
inline void fillIslandTables() {
  for (int x = 0; x < ISL_SIZE; x++) {
    uint8_t n[NC]; int v = x; for (int c = 0; c < NC; c++) { n[c] = v % 9; v /= 9; }
    ISL_ALL[x] = 0; for (int k = 0; k < 5; k++) ISL_ALL[x] += ISL[k][x] = islandValueSlow(k, n);
  }
}
inline int islandValue(int card, const uint8_t* n) { int x = islandIndex(n); return x < 0 ? islandValueSlow(card, n) : ISL[card][x]; }

struct FinalScore { int total, fac; };
inline FinalScore finalScore(const State& s, int i) {
  const PlayerS& p = s.p[i];
  return {p.cash + islandValue(p.card, p.island) - LOAN_PENALTY * p.loans + 3 * (sum5(p.cargo) + sum5(p.hold)) + 2 * hStored(p), fStored(p)};
}
// Win shares (ties split) of a finished game.
inline void winShares(const State& s, double* w) {
  int best = -100000, nb = 0; int key[MAXP];
  for (int i = 0; i < s.n; i++) { FinalScore f = finalScore(s, i); key[i] = f.total * 64 + f.fac; if (key[i] > best) best = key[i]; }
  for (int i = 0; i < s.n; i++) nb += key[i] == best;
  for (int i = 0; i < s.n; i++) w[i] = key[i] == best ? 1.0 / nb : 0.0;
}

inline void payBankCash(State& s, int amount) {   // the payer is debited by the caller
  int open[LOTS], k = 0;
  for (int i = 0; i < LOTS; i++) if (!(s.aOn[1] && s.aLot[1] == i)) open[k++] = i;
  for (int i = 0; i < k; i++) s.cashLot[open[i]] += amount / k + (i < amount % k ? 1 : 0);
}
inline int openContainerLots(const State& s, int* open) {
  int k = 0;
  for (int i = 0; i < LOTS; i++) if (!(s.aOn[0] && s.aLot[0] == i)) open[k++] = i;
  return k;
}

inline void winAuction(State& s, int kind, bool ask) {
  int w = s.aWho[kind], lot = s.aLot[kind];
  PlayerS& p = s.p[w];
  s.aOn[kind] = s.aLot[kind] = s.aWho[kind] = 0; s.tokens++;
  if (kind == 0) {
    for (int c = 0; c < NC; c++) { p.hold[c] += s.conLot[lot][c]; s.conLot[lot][c] = 0; }
    payBankCash(s, s.aCash); s.aCash = 0;
    return;
  }
  p.cash += s.cashLot[lot]; s.cashLot[lot] = 0;
  p.fres = p.hres = 0;
  uint8_t bag[NC]; int distinct = 0;
  for (int c = 0; c < NC; c++) { bag[c] = s.aF[c] + s.aH[c]; distinct += bag[c] > 0; s.aF[c] = s.aH[c] = 0; }
  if (ask && distinct > 1) {
    s.pend = P_PLACE; s.actor = w; memcpy(s.bagF, bag, NC);
    return;
  }
  int open[LOTS], k = openContainerLots(s, open), j = 0;
  for (int c = 0; c < NC; c++) for (int q = 0; q < bag[c]; q++) s.conLot[open[j++ % k]][c]++;
}

// The first non-empty pool the rules seize from: island, ship, holding, harbor, factory.
struct SeizeItem { uint8_t color, price; };   // price: 0 = none, else the dollar price
inline int seizeItems(const State& s, int v, SeizeItem* out) {
  const PlayerS& p = s.p[v]; int k = 0;
  for (const uint8_t* pool : {p.island, p.cargo, p.hold}) {
    for (int c = 0; c < NC; c++) if (pool[c]) out[k++] = {(uint8_t)c, 0};
    if (k) return k;
  }
  for (int i = 0; i < HP; i++) for (int c = 0; c < NC; c++) if (p.hd[i][c]) out[k++] = {(uint8_t)c, (uint8_t)hprice(i)};
  if (k) return k;
  for (int i = 0; i < FP; i++) for (int c = 0; c < NC; c++) if (p.fd[i][c]) out[k++] = {(uint8_t)c, (uint8_t)fprice(i)};
  return k;
}
inline void seizeOne(State& s, int v, SeizeItem it, int lotIndex) {
  PlayerS& p = s.p[v];
  if (it.price == 0) { uint8_t* pool = sum5(p.island) ? p.island : sum5(p.cargo) ? p.cargo : p.hold; pool[it.color]--; }
  else if (hStored(p)) p.hd[it.price - 2][it.color]--;
  else p.fd[it.price - 1][it.color]--;
  s.conLot[lotIndex][it.color]++;
}

inline void settleInterest(State& s) {
  PlayerS& p = s.p[s.cur];
  int paid = 0, unpaid = 0, loans = p.loans;
  for (int i = 0; i < loans; i++) {
    if (p.cash - paid < 1 && canLoan(s, s.cur)) { p.loans++; s.loanCards--; p.cash += LOAN; }
    if (p.cash - paid >= 1) paid++; else unpaid++;
  }
  p.cash -= paid; payBankCash(s, paid);
  if (!unpaid) return;
  // Seize by itself while there is no choice, else ask the player on the right.
  int open[LOTS], k = openContainerLots(s, open);
  State t = s; bool choice = false;
  for (int j = 0; j < unpaid && !choice; j++) {
    SeizeItem it[25]; int m = seizeItems(t, s.cur, it);
    if (m == 0) break;
    if (m > 1) choice = true; else seizeOne(t, s.cur, it[0], open[j % k]);
  }
  if (!choice) { s = t; return; }
  s.pend = P_SEIZE; s.actor = (s.cur + s.n - 1) % s.n; s.victim = s.cur; s.count = unpaid;
}

inline void endTurn(State& s) {
  if (endTriggered(s)) {
    for (int k = 0; k < 2; k++) if (s.aOn[k]) winAuction(s, k, false);
    s.over = 1; s.actor = 0;
    return;
  }
  s.cur = (s.cur + 1) % s.n; s.turn++;
  s.stage = S_INTEREST; s.used = s.produced = s.called = s.wonAuction = s.ended = 0;
}

inline void advance(State& s) {
  while (s.pend == P_NONE && !s.over) {
    if (s.stage == S_INTEREST) { s.stage = S_AUCTION; settleInterest(s); }
    else if (s.stage == S_AUCTION) {
      int kind = s.aOn[0] && s.aWho[0] == s.cur ? 0 : s.aOn[1] && s.aWho[1] == s.cur ? 1 : -1;
      if (kind < 0) s.stage = S_ACTIONS; else { s.wonAuction = 1; winAuction(s, kind, true); }
    } else if (s.ended || (s.used >= ACTIONS && !canRepay(s, s.cur))) endTurn(s);
    else { s.pend = P_ACTION; s.actor = s.cur; }
  }
}

inline int topBid(const State& s) { int t = 0; for (int i = 0; i < s.n; i++) if (s.cands >> i & 1) t = std::max<int>(t, s.bids[i]); return t; }

inline void askNextBid(State& s) {
  while (true) {
    if (s.nWait) { s.pend = s.runoff ? P_RUNOFF : P_BID; s.actor = s.wait[0]; return; }
    s.sealed = 0; memset(s.sealedAmt, 0, sizeof s.sealedAmt); memset(s.sealedLoans, 0, sizeof s.sealedLoans);
    int top = topBid(s), lead = 0, k = 0;
    for (int i = 0; i < s.n; i++) if ((s.cands >> i & 1) && s.bids[i] == top) { lead |= 1 << i; k++; }
    int before = s.cands; s.cands = lead;
    if (k > 1 && !s.runoff) {
      s.runoff = 1;
      for (int j = 1; j < s.n; j++) { int b = (s.deliverer + j) % s.n; if ((lead & before) >> b & 1) s.wait[s.nWait++] = b; }
    } else { s.pend = P_OUTCOME; s.actor = s.deliverer; return; }
  }
}

inline void settleDelivery(State& s, int to) {
  PlayerS& d = s.p[s.deliverer];
  for (int c = 0; c < NC; c++) { s.p[to].island[c] += d.cargo[c]; d.cargo[c] = 0; }
  s.dOn = s.runoff = s.cands = s.nWait = s.deliverer = 0; memset(s.bids, 0, sizeof s.bids);
  s.ended = 1;
}

inline void takeGrid(void* from, const void* g, int rows) { for (int i = 0; i < rows * NC; i++) static_cast<uint8_t*>(from)[i] -= flat(g)[i]; }

inline void harborBuy(State& s, int me, int owner, const Move& m) {
  PlayerS &b = s.p[me], &o = s.p[owner]; int cost = 0;
  for (int i = 0; i < HP; i++) for (int c = 0; c < NC; c++) if (int k = m.g1[i][c]) { o.hd[i][c] -= k; b.cargo[c] += k; cost += k * hprice(i); }
  b.cash -= cost; o.cash += cost;
}
inline void loadBank(State& s, int me, const Move& m) { for (int c = 0; c < NC; c++) { s.p[me].hold[c] -= m.bag[c]; s.p[me].cargo[c] += m.bag[c]; } }

inline void placeBankBid(State& s, int me, const Move& m) {
  PlayerS& p = s.p[me];
  if (m.c == 0) { p.cash -= m.amt; s.aCash = m.amt; return; }
  for (int i = 0; i < FP; i++) for (int c = 0; c < NC; c++) { p.fd[i][c] -= m.g1[i][c]; s.aF[c] += m.g1[i][c]; p.fres += m.g1[i][c]; }
  for (int i = 0; i < HP; i++) for (int c = 0; c < NC; c++) { p.hd[i][c] -= m.g2[i][c]; s.aH[c] += m.g2[i][c]; p.hres += m.g2[i][c]; }
}

inline void apply(State& s, const Move& m) {
  const int me = s.actor; PlayerS& p = s.p[me];
  s.pend = P_NONE;
  bool action = m.type <= M_RAISE;
  switch (m.type) {
    case M_BUILD_F: p.cash -= FAC_COST[p.nfac]; p.nfac++; p.fac |= 1 << m.a; s.supFac[m.a]--; break;
    case M_BUILD_W: p.cash -= WH_COST[p.wh]; p.wh++; s.supWh--; break;
    case M_PRODUCE: {   // g1: the whole factory district afterwards
      int d[NC] = {0};
      for (int i = 0; i < FP; i++) for (int c = 0; c < NC; c++) d[c] += m.g1[i][c] - p.fd[i][c];
      for (int c = 0; c < NC; c++) s.supply[c] -= d[c];
      memcpy(p.fd, m.g1, sizeof p.fd);
      p.cash -= WAGE; s.p[(me + s.n - 1) % s.n].cash += WAGE; s.produced = 1;
      break;
    }
    case M_FBUY: {      // a: seller, g1: bought, by factory price, g2: the whole harbor district afterwards
      PlayerS& o = s.p[m.a]; int cost = 0;
      for (int i = 0; i < FP; i++) for (int c = 0; c < NC; c++) cost += m.g1[i][c] * fprice(i);
      takeGrid(o.fd, m.g1, FP); memcpy(p.hd, m.g2, sizeof p.hd); p.cash -= cost; o.cash += cost;
      break;
    }
    case M_HBUY: harborBuy(s, me, p.harb, m); break;
    case M_LOAD: loadBank(s, me, m); break;
    case M_SAIL:        // a: destination, b: harbor owner, c: 0 no anchor action, 1 buy, 2 load
      p.loc = m.a; p.harb = m.a == HARBOR ? m.b : -1;
      if (m.c == 1) harborBuy(s, me, m.b, m);
      else if (m.c == 2) loadBank(s, me, m);
      else if (m.a == ISLAND) {
        s.dOn = 1; s.deliverer = me; s.runoff = 0; s.cands = 0; s.nWait = 0;
        for (int j = 1; j < s.n; j++) { int b = (me + j) % s.n; s.cands |= 1 << b; s.wait[s.nWait++] = b; s.bids[b] = 0; }
        askNextBid(s);
      }
      break;
    case M_REPRICE: if (m.a == 0) memcpy(p.fd, m.g1, sizeof p.fd); else memcpy(p.hd, m.g1, sizeof p.hd); break;
    case M_START:       // a: lot, c: 0 cash bid (amt), 1 container bid (g1 factory, g2 harbor)
      s.aOn[m.c] = 1; s.aLot[m.c] = m.a; s.aWho[m.c] = me; s.tokens--; s.called = 1; placeBankBid(s, me, m);
      break;
    case M_RAISE: {
      int old = s.aWho[m.c]; PlayerS& o = s.p[old]; uint8_t bf[NC], bh[NC];
      memcpy(bf, s.aF, NC); memcpy(bh, s.aH, NC);
      if (m.c == 0) o.cash += s.aCash;
      else { o.fres = o.hres = 0; memset(s.aF, 0, NC); memset(s.aH, 0, NC); }
      s.aWho[m.c] = me; placeBankBid(s, me, m); s.called = 1;
      if (m.c == 1) { s.pend = P_RESHELVE; s.actor = old; memcpy(s.bagF, bf, NC); memcpy(s.bagH, bh, NC); }
      break;
    }
    case M_LOAN: p.loans++; s.loanCards--; p.cash += LOAN; break;
    case M_REPAY: p.loans--; s.loanCards++; p.cash -= LOAN; break;
    case M_END: s.ended = 1; break;
    case M_BID:
      p.loans += m.loans; s.loanCards -= m.loans; p.cash += LOAN * m.loans - m.amt;
      s.bids[me] += m.amt; s.sealed |= 1 << me; s.sealedAmt[me] = m.amt; s.sealedLoans[me] = m.loans;
      s.nWait--; memmove(s.wait, s.wait + 1, s.nWait); s.wait[s.nWait] = 0;
      askNextBid(s);
      break;
    case M_ACCEPT:
      p.cash += 2 * s.bids[m.a];
      for (int i = 0; i < s.n; i++) if (i != s.deliverer && i != m.a) s.p[i].cash += s.bids[i];
      settleDelivery(s, m.a);
      break;
    case M_BUYOUT: {
      int price = topBid(s);
      p.loans += m.loans; s.loanCards -= m.loans; p.cash += LOAN * m.loans - price; payBankCash(s, price);
      for (int i = 0; i < s.n; i++) if (i != s.deliverer) s.p[i].cash += s.bids[i];
      settleDelivery(s, s.deliverer);
      break;
    }
    case M_RESHELVE: memcpy(p.fd, m.g1, sizeof p.fd); memcpy(p.hd, m.g2, sizeof p.hd); memset(s.bagF, 0, NC); memset(s.bagH, 0, NC); break;
    case M_PLACE: {     // g1 read flat: the colours in order, amt: how many
      int open[LOTS], k = openContainerLots(s, open);
      for (int j = 0; j < m.amt; j++) s.conLot[open[j % k]][flat(m.g1)[j]]++;
      memset(s.bagF, 0, NC);
      break;
    }
    case M_SEIZE: {     // g1 read flat: (colour, price) pairs, amt: how many
      int open[LOTS], k = openContainerLots(s, open);
      for (int j = 0; j < m.amt; j++) seizeOne(s, s.victim, {flat(m.g1)[2 * j], flat(m.g1)[2 * j + 1]}, open[j % k]);
      s.victim = s.count = 0;
      break;
    }
  }
  if (action) s.used++;
  advance(s);
}
