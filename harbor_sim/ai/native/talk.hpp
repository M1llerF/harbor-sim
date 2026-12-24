// Promises on the fast engine: did somebody keep one, which moves keep one, and what is a deal worth to every seat.
// did() and follow() mirror did() and Pact in harbor_sim/parley.py. lab/check_pacts.py compares them.
#pragma once
#include "policy.hpp"

enum Deed : int8_t { D_SELL, D_MAKE, D_BUY, D_SHIP, D_BID, D_PASS, D_SHUN, D_RUSH, D_LOWER, D_VISIT, D_YIELD };
enum DutyState : int8_t { OPEN = -1, BROKEN = 0, KEPT = 1, VOID = 2 };
constexpr int AWAITED = 3;             // turns of a seat in which its delivery may come, before a bid promised for it lapses

#pragma pack(push, 1)
struct Term { int8_t deed, color, side, price, seat, count, who, turns, trade; };   // trade: buys what the duty before it puts on sale
struct Duty {                          // one half of a deal. `after`: the duty that must be kept before this one is due, or -1
  Term t; int16_t since; int8_t after, state;
  int8_t left, able;                   // whole turns it may still take (0: not begun), and whether it could have been done
  float chance;                        // how likely its owner means to keep it
};
#pragma pack(pop)
constexpr int MAX_DUTIES = 16;

inline bool refrains(int deed) { return deed == D_PASS || deed == D_SHUN || deed == D_YIELD; }   // kept by not doing something
inline bool shown(int deed) { return deed == D_SELL || deed == D_LOWER; }                        // judged by what is on show at the end of a turn

// What a judge has to know of the position before a move: what was pending, and who held the two auctions at the Bank.
inline int moment(const State& s) { int m = s.pend; for (int k = 0; k < 2; k++) if (s.aOn[k]) m |= (s.aWho[k] + 1) << (8 + 4 * k); return m; }
inline int pendOf(int m) { return m & 255; }
inline int holder(int m, int kind) { return (m >> (8 + 4 * kind) & 15) - 1; }

inline int boughtFrom(const Move& m, const State& after, int who, int* n, int most = 99) {   // the seller, and how many of each colour for `most` or less
  int seller = -1, rows = HP, low = 2; const uint8_t* g = flat(m.g1);
  if (m.type == M_FBUY) { seller = m.a; rows = FP; low = 1; }
  else if (m.type == M_HBUY) seller = after.p[who].harb;
  else if (m.type == M_SAIL && m.c == 1) seller = m.b;
  if (seller >= 0) for (int c = 0; c < NC; c++) { n[c] = 0; for (int i = 0; i < rows && i + low <= most; i++) n[c] += g[i * NC + c]; }
  return seller;
}
inline int stock(const PlayerS& q, int side, int c, int most = 99) {     // how many of a colour a store has for `most` or less
  int k = 0;
  if (side == 0) { for (int i = 0; i < FP; i++) if (fprice(i) <= most) k += q.fd[i][c]; }
  else for (int i = 0; i < HP; i++) if (hprice(i) <= most) k += q.hd[i][c];
  return k;
}

// For what is kept by not doing it: whether it breaks the promise. For BID -1 until the bids are open.
inline int did(const Term& t, int before, int actor, const Move& m, const State& after) {
  const int was = pendOf(before);
  if (t.deed == D_BID) {
    if (was != P_BID || after.pend == P_BID || !after.dOn || after.deliverer != t.seat || t.who == t.seat) return -1;
    return after.bids[t.who] >= t.price;
  }
  if (t.deed == D_YIELD) {
    if (m.type == M_RAISE) return actor == t.who && holder(before, m.c) == t.seat;
    return (was == P_BID || was == P_RUNOFF) && after.dOn && after.pend != was && after.bids[t.seat] > 0 && after.bids[t.who] > after.bids[t.seat];
  }
  if (actor != t.who) return 0;
  const PlayerS& q = after.p[t.who]; int n[NC] = {};
  switch (t.deed) {
    case D_SELL: return stock(q, t.side, t.color, t.price) >= t.count;
    case D_LOWER: { int all = 0, cheap = 0; for (int c = 0; c < NC; c++) { all += stock(q, t.side, c); cheap += stock(q, t.side, c, t.price); } return all && cheap == all; }
    case D_VISIT: return q.loc == HARBOR && q.harb == t.seat;
    case D_MAKE: if (t.count > 1) return stock(q, 0, t.color) >= t.count; if (m.type == M_BUILD_F && m.a == t.color) return 1;   // fall through
    case D_RUSH: return m.type == M_PRODUCE && (q.fac >> t.color & 1);
    case D_SHIP: return m.type == M_SAIL && m.a == ISLAND && q.cargo[t.color] > 0;
    case D_PASS: return m.type == M_START || m.type == M_RAISE;
    case D_SHUN: return boughtFrom(m, after, t.who, n) == t.seat && n[0] + n[1] + n[2] + n[3] + n[4] > 0;
    case D_BUY: return boughtFrom(m, after, t.who, n, t.price) == t.seat && n[t.color] >= t.count;
  }
  return 0;
}

inline bool forSale(const PlayerS& q, const Term& t) {     // whether the goods of a sale are still there, at the agreed price
  return stock(q, 0, t.color, t.price) >= t.count || stock(q, 1, t.color, t.price) >= t.count;
}
inline int patience(const Term& t) { return t.deed == D_BID ? AWAITED : std::max<int>({1, t.turns, t.deed == D_MAKE ? t.count : 1}); }
// Whether its owner could do it in a turn that starts here, as far as the open position tells.
inline bool possible(const Term& t, const State& s) {
  const PlayerS& q = s.p[t.who]; const int c = t.color;
  const bool makes = (q.fac >> c & 1) && s.supply[c] > 0 && fSpace(q) > 0 && q.cash >= WAGE;
  switch (t.deed) {
    case D_SELL: {
      const int missing = t.count - stock(q, t.side, c);
      if (t.side == 0) return missing <= (int)makes;
      int there = 0; for (int i = 0; i < s.n; i++) if (i != t.who) there += stock(s.p[i], 0, c);
      return missing <= std::max(0, std::min({there, hSpace(q), (int)q.cash}));
    }
    case D_MAKE: return makes || (!(q.fac >> c & 1) && s.supFac[c] > 0 && q.nfac < MAX_FAC && FAC_COST[q.nfac] <= q.cash);
    case D_RUSH: return makes;
    case D_BUY: {
      const PlayerS& o = s.p[t.seat];
      return q.cash >= t.count * t.price && ((hSpace(q) >= t.count && stock(o, 0, c, t.price) >= t.count) || (shipSpace(q) >= t.count && stock(o, 1, c, t.price) >= t.count));
    }
    case D_SHIP: return q.cargo[c] > 0;
    case D_LOWER: return (t.side == 0 ? fStored(q) : hStored(q)) > 0;
  }
  return true;
}
inline bool due(const Duty* d, int k) { return d[k].state == OPEN && (d[k].after < 0 || d[d[k].after].state == KEPT); }

// What a move makes of a promise that is due. It is broken only if it could have been done, else it lapses.
inline int judged(Duty& d, int turn, int before, int actor, const Move& m, const State& after) {
  const Term& t = d.t;
  if (!d.left) d.left = patience(t);
  const bool ends = m.type == M_END || after.turn > turn || after.over;
  const bool whole = ends && actor == (t.deed == D_BID ? t.seat : t.who) && turn > d.since;
  d.left -= whole;
  const bool last = whole && d.left <= 0;
  int done = did(t, before, actor, m, after);
  if (shown(t.deed)) done = done && ends;                         // what is on show once the seller is done
  if (refrains(t.deed)) return done ? BROKEN : last ? KEPT : OPEN;
  if (done == 1) return KEPT;
  if (t.deed == D_BID && done == 0) return after.p[t.who].cash + after.bids[t.who] >= t.price ? BROKEN : VOID;
  if (!d.able && after.cur == t.who && after.pend == P_ACTION) d.able = possible(t, after);
  return !last ? OPEN : d.able && (t.deed != D_BUY || forSale(after.p[t.seat], t)) ? BROKEN : VOID;
}

// Later duties come after the ones they wait for, so going backwards one move never settles both halves.
inline void follow(Duty* d, int nd, int turn, int before, int actor, const Move& m, const State& after) {
  for (int k = nd - 1; k >= 0; k--) {
    const Term& t = d[k].t;
    if (t.trade && d[k].state == OPEN && d[d[k].after].state == OPEN && did(t, before, actor, m, after) == 1) {
      d[k].state = d[d[k].after].state = KEPT; k = d[k].after; continue;      // sold already, so both did their part
    }
    if (!due(d, k)) continue;
    const int state = judged(d[k], turn, before, actor, m, after);
    if (state == OPEN) continue;
    d[k].state = state;
    for (int j = k + 1; j < nd; j++) if (d[j].after == k) { if (state == KEPT) d[j].since = turn; else d[j].state = VOID; }
  }
}

inline bool onShow(const State& s, const Term& t) { static const Move none = {}; return did(t, P_ACTION, t.who, none, s) == 1; }

// Moves that keep a promise now. Returns false if none does. `opener` is then a move that prepares one, if there is any.
inline bool dutyMoves(const State& s, const Mind& mind, const Term& t, MoveList& out, Move* opener, bool* canOpen) {
  const int me = mind.me, from = out.n, c = t.color; const PlayerS& q = s.p[me]; *canOpen = false;
  auto leave = [&] { if (q.loc != OCEAN && s.used == 0) { memset(opener, 0, sizeof *opener); opener->type = M_SAIL; opener->a = OCEAN; opener->b = -1; *canOpen = true; } };
  auto cheapest = [&](const void* grid, int rows, int base, void* took, int* cost) {
    int k = t.count; *cost = 0;
    for (int i = 0; i < rows && k && i + base <= t.price; i++) { int n = std::min<int>(k, flat(grid)[i * NC + c]); static_cast<uint8_t*>(took)[i * NC + c] = n; k -= n; *cost += n * (i + base); }
    return k == 0;
  };
  switch (t.deed) {
    case D_SELL:
      if (t.price < (t.side ? 2 : 1)) break;
      if (t.side == 0) {
        const int row = std::min<int>(t.price, FP) - 1;
        if (!s.produced && q.cash >= WAGE && (q.fac >> c & 1) && s.supply[c]) {
          int first = out.n; produceMoves(s, me, row, out);
          for (int k = first; k < out.n; k++) if (row != mind.fPrice - 1)     // only this colour at the promised price
            for (int x = 0; x < NC; x++) if (x != c) { out.m[k].g1[mind.fPrice - 1][x] += out.m[k].g1[row][x]; out.m[k].g1[row][x] = 0; }
        }
        int have = 0; for (int i = 0; i < FP; i++) have += q.fd[i][c];
        if (have >= t.count) { Move& m = out.add(M_REPRICE); memcpy(m.g1, q.fd, sizeof q.fd); for (int i = 0; i < FP; i++) m.g1[i][c] = 0; m.g1[row][c] = have; }
      } else {
        const int row = std::min<int>(t.price, HP + 1) - 2;
        int have = 0; for (int i = 0; i < HP; i++) have += q.hd[i][c];
        if (have >= t.count) { Move& m = out.add(M_REPRICE); m.a = 1; memcpy(m.g1, q.hd, sizeof q.hd); for (int i = 0; i < HP; i++) m.g1[i][c] = 0; m.g1[row][c] = have; }
        else for (int o = 0; o < s.n; o++) if (o != me && hSpace(q) >= t.count - have && out.n < 150) {
          uint8_t took[HP][NC] = {}; int k = t.count - have, cost = 0;
          for (int i = 0; i < FP && k; i++) { int n = std::min<int>(k, s.p[o].fd[i][c]); took[i][c] = n; k -= n; cost += n * fprice(i); }
          if (k || cost > q.cash) continue;
          Move& m = out.add(M_FBUY); m.a = o; memcpy(m.g1, took, FP * NC); memcpy(m.g2, q.hd, sizeof q.hd);
          for (int i = 0; i < HP; i++) m.g2[i][c] = 0;
          m.g2[row][c] = t.count;
        }
      }
      break;
    case D_LOWER: {
      if (t.price < (t.side ? 2 : 1) || !(t.side ? hStored(q) : fStored(q))) break;
      const int row = std::min<int>(t.price - (t.side ? 2 : 1), (t.side ? HP : FP) - 1), rows = t.side ? HP : FP;
      Move& m = out.add(M_REPRICE); m.a = t.side; const uint8_t* g = t.side ? flat(q.hd) : flat(q.fd);
      for (int i = 0; i < rows; i++) for (int x = 0; x < NC; x++) m.g1[std::min(i, row)][x] += g[i * NC + x];
      break;
    }
    case D_VISIT:
      if (q.loc == HARBOR && q.harb == t.seat) break;
      if (q.loc != OCEAN) { leave(); break; }
      if (shipSpace(q)) { float gains[160]; harborCandidates(s, mind, t.seat, false, out, gains, mind.late(s)); }
      { Move& m = out.add(M_SAIL); m.a = HARBOR; m.b = t.seat; }
      break;
    case D_MAKE:
      if (!(q.fac >> c & 1) && q.nfac < MAX_FAC && FAC_COST[q.nfac] <= q.cash && s.supFac[c]) out.add(M_BUILD_F).a = c;   // fall through
    case D_RUSH:
      if ((q.fac >> c & 1) && !s.produced && q.cash >= WAGE) produceMoves(s, me, mind.fPrice - 1, out);
      break;
    case D_SHIP:
      if (!q.cargo[c]) break;
      if (q.loc == OCEAN) out.add(M_SAIL).a = ISLAND; else leave();
      break;
    case D_BUY: {
      const PlayerS& o = s.p[t.seat]; int cost; uint8_t took[HP][NC] = {};
      if (hSpace(q) >= t.count && cheapest(o.fd, FP, 1, took, &cost) && cost <= q.cash) {
        Move& m = out.add(M_FBUY); m.a = t.seat; memcpy(m.g1, took, FP * NC);
        gatherAt(m.g2, q.hd, HP, mind.hPrice - 2); gatherAt(m.g2, took, FP, mind.hPrice - 2);
      }
      memset(took, 0, sizeof took);
      if (shipSpace(q) < t.count || !cheapest(o.hd, HP, 2, took, &cost) || cost > q.cash) break;
      if (q.loc != OCEAN && !(q.loc == HARBOR && q.harb == t.seat)) { leave(); break; }
      uint8_t cargo[NC]; const float lt = mind.late(s); int cash = q.cash - cost;     // the promised ones, then whatever else pays
      for (int x = 0; x < NC; x++) { cargo[x] = q.cargo[x]; for (int i = 0; i < HP; i++) cargo[x] += took[i][x]; }
      while (true) {
        Move& m = out.add(q.loc == OCEAN ? M_SAIL : M_HBUY); if (q.loc == OCEAN) { m.a = HARBOR; m.b = t.seat; m.c = 1; } memcpy(m.g1, took, sizeof took);
        if (sum5(cargo) >= SHIP_CAP || out.n > 150) break;
        float here = mind.cargoWorth(s, cargo, lt), top = 0; int tc = -1, ti = -1;
        for (int x = 0; x < NC; x++) for (int i = 0; i < HP; i++) if (o.hd[i][x] > took[i][x]) {
          if (hprice(i) > cash) break;
          cargo[x]++; float g = mind.cargoWorth(s, cargo, lt) - here - hprice(i); cargo[x]--;
          if (g > top) { top = g; tc = x; ti = i; }
          break;
        }
        if (tc < 0) break;
        cargo[tc]++; took[ti][tc]++; cash -= hprice(ti);
      }
      break;
    }
  }
  Term one = t; if (t.deed == D_MAKE) one.count = 1;       // of several the next one
  int kept = from;                     // the ones that really do it
  for (int k = from; k < out.n; k++) {
    State a = s; apply(a, out.m[k]);
    bool good = did(one, moment(s), me, out.m[k], a) == 1;
    if (good && t.deed == D_RUSH) good = a.supply[c] < s.supply[c];
    if (good) out.m[kept++] = out.m[k];
  }
  out.n = kept;
  return kept > from;
}

// policyMove for a player who keeps the promises marked in `live`.
inline Move honestMove(const State& s, Table& t, Rng& rng, const Duty* d, int nd, const bool* live) {
  const int me = s.actor; int mine[MAX_DUTIES], k = 0;
  if (s.pend == P_BID || (s.pend == P_ACTION && s.used < ACTIONS))
    for (int i = 0; i < nd; i++) if (d[i].t.who == me && live[i] && due(d, i)) mine[k++] = i;
  if (!k) return policyMove(s, t, rng);
  if (s.pend == P_BID) {
    Move m = policyMove(s, t, rng); const PlayerS& q = s.p[me];
    for (int j = 0; j < k; j++) { const Term& x = d[mine[j]].t;
      if (x.deed == D_YIELD && s.deliverer != x.seat) { m.amt = 0; m.loans = 0; }
      if (x.deed != D_BID || x.seat != s.deliverer || m.amt >= x.price) continue;
      if (q.cash >= x.price) { m.amt = x.price; m.loans = 0; } else if (canLoan(s, me) && q.cash + LOAN >= x.price) { m.amt = x.price; m.loans = 1; } }
    return m;
  }
  Memory& mem = t.mem[me]; remember(s, mem, me); Mind mind(s, t, me);
  MoveList list; policyMoves(s, mind, list); const int base = list.n; Move opener, open; bool canOpen = false, any = false;
  for (int j = 0; j < k; j++) {
    const Term& x = d[mine[j]].t;
    if (x.deed == D_BID || refrains(x.deed) || list.n > 120 || (shown(x.deed) && onShow(s, x))) continue;
    bool can; if (dutyMoves(s, mind, x, list, &open, &can)) any = true; else if (can) { opener = open; canOpen = true; }
  }
  if (!any && canOpen) return opener;
  float values[160]; valueMoves(s, mind, list, values, rng);
  int b = -1;
  for (int pass = any ? 0 : 1; pass < 2 && b < 0; pass++)
    for (int i = pass ? 0 : base; i < (pass ? base : list.n); i++) {
      bool ok = pass || values[i] > -1e5f;
      for (int j = 0; j < k && ok; j++) { const Term& x = d[mine[j]].t;
        if (x.deed == D_PASS) ok = list.m[i].type != M_START && list.m[i].type != M_RAISE;
        if (x.deed == D_YIELD) ok = !(list.m[i].type == M_RAISE && s.aWho[list.m[i].c] == x.seat);
        if (shown(x.deed) && ok && onShow(s, x)) { State a = s; apply(a, list.m[i]); ok = onShow(a, x); }
        if (x.deed == D_SHUN) { int n[NC]; ok = boughtFrom(list.m[i], s, me, n) != x.seat; } }
      if (ok && (b < 0 || values[i] > values[b] + 1e-6f)) b = i;
    }
  if (b < 0) b = 0;
  if (list.m[b].type == M_LOAN || list.m[b].type == M_REPAY) { mem.loanTurn = s.turn; mem.loanMove = list.m[b].type; }
  return list.m[b];
}
