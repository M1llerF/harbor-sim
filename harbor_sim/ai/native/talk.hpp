// Promises on the fast engine: did somebody keep one, which moves keep one, and what is a deal worth to every seat.
// did() and follow() mirror did() and Pact in harbor_sim/parley.py. tests/test_ai_promises.py compares them.
#pragma once
#include "policy.hpp"

enum Deed : int8_t { D_SELL, D_MAKE, D_BUY, D_SHIP, D_BID, D_PASS, D_SHUN, D_RUSH, D_LOWER, D_VISIT, D_YIELD };
enum DutyState : int8_t { OPEN = -1, BROKEN = 0, KEPT = 1, VOID = 2, EXPIRED = 3 };   // VOID: it never could be done, or never came to it
enum Span : int8_t { IN_TURNS, THIS, READY, DELIVERY, END };
constexpr int AWAITED = 3;             // turns of a seat in which its delivery may come, before a bid promised for it expires

#pragma pack(push, 1)
// `colors` is a mask of colours, any of which will do. `seat` is one too for a boycott, else a single seat.
// `trade`: buys what the duty before it puts on sale.
struct Term { int8_t deed, colors, side, price, seat, count, who, turns, span, trade; };
struct Duty {                          // one half of a deal. `after`: the duty that must be kept before this one is due, or -1
  Term t; int16_t since; int8_t after, state;
  int8_t mate;                         // 1 if the other half comes right after this one, -1 if right before, 0 if there is none
  int8_t left, able, there;            // whole turns it may still take (0: not begun), whether it could have been done, and whether its goods were for sale
  int8_t other;                        // to whom it was promised, -1 if we do not know
  float chance;                        // how likely its owner means to keep it
};
#pragma pack(pop)
constexpr int MAX_DUTIES = 20;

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
inline bool has(int mask, int k) { return mask >> k & 1; }
inline int firstOf(int mask) { int c = 0; while (c < 7 && !has(mask, c)) c++; return c; }
inline int stockOf(const PlayerS& q, int side, int colors, int most = 99) { int k = 0; for (int c = 0; c < NC; c++) if (has(colors, c)) k += stock(q, side, c, most); return k; }
inline int countOf(const int* n, int colors) { int k = 0; for (int c = 0; c < NC; c++) if (has(colors, c)) k += n[c]; return k; }
inline int cargoOf(const PlayerS& q, int colors) { int k = 0; for (int c = 0; c < NC; c++) if (has(colors, c)) k += q.cargo[c]; return k; }
inline int boughtBy(const Term& t, const Move& m, const State& after) {       // how many containers a move buys as a BUY says
  int n[NC] = {}; return boughtFrom(m, after, t.who, n, t.price) == t.seat ? countOf(n, t.colors) : 0;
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
    case D_SELL: return stockOf(q, t.side, t.colors, t.price) >= t.count;
    case D_LOWER: { int all = 0, cheap = 0; for (int c = 0; c < NC; c++) { all += stock(q, t.side, c); cheap += stock(q, t.side, c, t.price); } return all && cheap == all; }
    case D_VISIT: return q.loc == HARBOR && q.harb == t.seat;
    case D_MAKE: if (t.count > 1) return stockOf(q, 0, t.colors) >= t.count; if (m.type == M_BUILD_F && has(t.colors, m.a)) return 1;   // fall through
    case D_RUSH: return m.type == M_PRODUCE && (q.fac & t.colors);
    case D_SHIP: return m.type == M_SAIL && m.a == ISLAND && cargoOf(q, t.colors) > 0;
    case D_PASS: return m.type == M_START || m.type == M_RAISE;
    case D_SHUN: { const int seller = boughtFrom(m, after, t.who, n); return seller >= 0 && has(t.seat, seller) && n[0] + n[1] + n[2] + n[3] + n[4] > 0; }
    case D_BUY: return boughtBy(t, m, after) >= t.count;
  }
  return 0;
}

inline bool forSale(const State& s, const Term& t) {       // whether the goods of a sale can still be bought at the price that was agreed
  return stockOf(s.p[t.seat], 0, t.colors, t.price) >= t.count || stockOf(s.p[t.seat], 1, t.colors, t.price) >= t.count;
}
inline int patience(const Term& t) { return t.deed == D_BID ? AWAITED : std::max<int>({1, t.turns, t.deed == D_MAKE ? t.count : 1}); }
// Whether its owner could do it in a turn that starts here, as far as the open position tells.
inline bool possible(const Term& t, const State& s) {
  const PlayerS& q = s.p[t.who]; int makes = 0, builds = 0;
  for (int c = 0; c < NC; c++) if (has(t.colors, c)) {
    const bool own = q.fac >> c & 1;
    makes += own && s.supply[c] > 0 && fSpace(q) > 0 && q.cash >= WAGE;
    builds += !own && s.supFac[c] > 0 && q.nfac < MAX_FAC && FAC_COST[q.nfac] <= q.cash;
  }
  switch (t.deed) {
    case D_SELL: {
      const int missing = t.count - stockOf(q, t.side, t.colors);
      if (t.side == 0) return missing <= std::min(makes, (int)fSpace(q));          // a turn makes one of each colour
      int there = 0; for (int i = 0; i < s.n; i++) if (i != t.who) there += stockOf(s.p[i], 0, t.colors);
      return missing <= std::max(0, std::min({there, (int)hSpace(q), (int)q.cash}));
    }
    case D_MAKE: return makes || builds;
    case D_RUSH: return makes;
    case D_BUY: {
      const PlayerS& o = s.p[t.seat];
      return q.cash >= t.count * t.price && ((hSpace(q) >= t.count && stockOf(o, 0, t.colors, t.price) >= t.count)
                                             || (shipSpace(q) >= t.count && stockOf(o, 1, t.colors, t.price) >= t.count));
    }
    case D_SHIP: return cargoOf(q, t.colors) > 0;
    case D_LOWER: return (t.side == 0 ? fStored(q) : hStored(q)) > 0;
    case D_BID: return false;                                      // not before the cargo is there
  }
  return true;
}
inline bool due(const Duty* d, int k) { return d[k].state == OPEN && (d[k].after < 0 || d[d[k].after].state == KEPT); }
// Somebody who has no part in a deal can take away what it is about: mostly they buy the goods first. That breaks no promise.
// Whoever loses by it is the buyer, or the one to whom the thing was promised.
constexpr int CROSS_TURNS = 2;         // own turns for which somebody may stay away from whoever crossed them
inline bool reachable(const Term& t, const State& s) { return t.deed == D_BUY ? forSale(s, t) : possible(t, s); }
inline int loser(const Duty& d) { return d.t.deed == D_BUY ? d.t.who : d.other; }
inline bool partOf(const Duty& d, int seat) { return d.t.who == seat || d.other == seat || (d.t.deed == D_BUY && d.t.seat == seat); }
inline uint32_t reach(const Duty* d, int nd, const State& s) { uint32_t m = 0; for (int k = 0; k < nd; k++) if (due(d, k) && !refrains(d[k].t.deed) && reachable(d[k].t, s)) m |= 1u << k; return m; }
inline Duty keepsAway(int who, int from, int turn) { Duty d = {}; d.t = {D_SHUN, 0, 0, 0, (int8_t)(1 << from), 1, (int8_t)who, CROSS_TURNS, IN_TURNS, 0}; d.since = turn; d.after = d.state = d.other = -1; d.chance = 1; return d; }
inline bool waits(const Duty& d) { return d.t.span == READY && !d.able; }         // its turns do not count yet
inline bool counts(const Duty& d) { return d.t.span == IN_TURNS || (d.t.span == READY && d.t.deed != D_BID); }
// Notes what could be done now.
inline void look(Duty& d, const State& s) {
  d.there = d.there || (d.t.deed == D_BUY && forSale(s, d.t));
  if (s.cur == d.t.who && s.pend == P_ACTION && s.used < ACTIONS) d.able = d.able || possible(d.t, s);
}

// What a move makes of a promise that is due, as Pact._judge says.
inline int judged(Duty& d, int turn, int before, int actor, const Move& m, const State& after) {
  const Term& t = d.t;
  if (!d.left) d.left = patience(t);
  const bool ends = m.type == M_END || after.turn > turn || after.over;
  const int ender = after.turn > turn ? (after.cur + after.n - 1) % after.n : actor;      // (an answer of others may end a turn)
  const bool mine = ends && ender == (t.deed == D_BID ? t.seat : t.who);          // a bid waits for a delivery
  bool out = t.span == THIS ? ends : t.span == END ? after.over : t.span == DELIVERY ? m.type == M_ACCEPT || m.type == M_BUYOUT : false;
  if (mine && counts(d) && turn > d.since && !waits(d)) out = --d.left <= 0;
  const bool last = out || after.over;
  int done = did(t, before, actor, m, after);
  if (shown(t.deed)) done = (mine || last) && did(t, before, t.who, m, after) == 1;      // what is on show once the seller is done
  if (refrains(t.deed)) return done == 1 ? BROKEN : last ? KEPT : OPEN;
  if (done == 1) return KEPT;
  if (t.deed == D_BID && done == 0) return after.p[t.who].cash + after.bids[t.who] >= t.price ? BROKEN : VOID;
  if (!last) { look(d, after); return OPEN; }
  const bool gone = t.deed == D_BUY && !forSale(after, t);
  if (d.able && out && !gone) return BROKEN;
  if (!out && !waits(d)) return EXPIRED;                             // the game ended first
  return d.able || t.deed == D_BID || (gone && d.there) ? EXPIRED : VOID;
}

// One deal after a move: the duty `a` and its other half `b`, if there is one, as Pact.follow says.
inline void followDeal(Duty* a, Duty* b, int turn, int before, int actor, const Move& m, const State& after) {
  bool settled = false;
  if (b && b->t.trade && a->state == OPEN && b->state == OPEN && did(b->t, before, actor, m, after) == 1) { a->state = b->state = KEPT; return; }  // sold already
  Duty* both[2] = {a, b}; bool on[2] = {a->state == OPEN, b && b->state == OPEN && (b->after < 0 || a->state == KEPT)};
  int fate[2] = {OPEN, OPEN};
  for (int h = 0; h < 2; h++) if (on[h]) {
    fate[h] = judged(*both[h], turn, before, actor, m, after); settled |= fate[h] != OPEN;
    if (fate[h] != OPEN && fate[h] != KEPT) break;
  }
  for (int h = 0; h < 2; h++) if (fate[h] != OPEN) {
    both[h]->state = fate[h]; Duty* other = both[1 - h];
    if (fate[h] != KEPT && other && other->state == OPEN && fate[1 - h] == OPEN) other->state = VOID;
  }
  if (settled && b && b->after >= 0 && a->state == KEPT && b->state == OPEN && !on[1]) { b->since = turn; if (after.over) b->state = EXPIRED; }
  for (Duty* d : both) if (d && d->state == OPEN && d->t.deed == D_BUY && actor == d->t.who) {      // what was agreed on may be bought bit by bit
    const int n = boughtBy(d->t, m, after); if (n < d->t.count) d->t.count -= n;
  }
}
inline void follow(Duty* d, int nd, int turn, int before, int actor, const Move& m, const State& after) {
  for (int k = 0; k < nd; k += d[k].mate > 0 ? 2 : 1) if (d[k].state == OPEN || (d[k].mate > 0 && d[k + 1].state == OPEN))
    followDeal(d + k, d[k].mate > 0 ? d + k + 1 : nullptr, turn, before, actor, m, after);
}

inline bool onShow(const State& s, const Term& t) { static const Move none = {}; return did(t, P_ACTION, t.who, none, s) == 1; }

// Moves that may keep a promise about the colours in `colors`. `opener` is one that prepares it, if there is any.
inline void waysTo(const State& s, const Mind& mind, const Term& t, const int colors, MoveList& out, Move* opener, bool* canOpen) {
  const int me = mind.me; const PlayerS& q = s.p[me];
  auto leave = [&] { if (q.loc != OCEAN && s.used == 0) { memset(opener, 0, sizeof *opener); opener->type = M_SAIL; opener->a = OCEAN; opener->b = -1; *canOpen = true; } };
  auto cheapest = [&](const void* grid, int rows, int base, void* took, int* cost) {
    int k = t.count; *cost = 0;
    for (int i = 0; i < rows && k && i + base <= t.price; i++) for (int c = 0; c < NC; c++) if (has(colors, c)) {
      int n = std::min<int>(k, flat(grid)[i * NC + c]); static_cast<uint8_t*>(took)[i * NC + c] = n; k -= n; *cost += n * (i + base);
    }
    return k == 0;
  };
  switch (t.deed) {
    case D_SELL:
      if (t.price < (t.side ? 2 : 1)) break;
      if (t.side == 0) {
        const int row = std::min<int>(t.price, FP) - 1;
        bool makes = false; for (int c = 0; c < NC; c++) makes |= has(colors & q.fac, c) && s.supply[c];
        if (!s.produced && q.cash >= WAGE && makes) {
          int first = out.n; produceMoves(s, me, row, out);
          for (int k = first; k < out.n; k++) if (row != mind.fPrice - 1)     // only these colours at the promised price
            for (int x = 0; x < NC; x++) if (!has(colors, x)) { out.m[k].g1[mind.fPrice - 1][x] += out.m[k].g1[row][x]; out.m[k].g1[row][x] = 0; }
        }
        if (stockOf(q, 0, colors) >= t.count) { Move& m = out.add(M_REPRICE); memcpy(m.g1, q.fd, sizeof q.fd); for (int c = 0; c < NC; c++) if (has(colors, c)) { for (int i = 0; i < FP; i++) m.g1[i][c] = 0; m.g1[row][c] = stock(q, 0, c); } }
      } else {
        const int row = std::min<int>(t.price, HP + 1) - 2;
        const int have = stockOf(q, 1, colors);
        if (have >= t.count) { Move& m = out.add(M_REPRICE); m.a = 1; memcpy(m.g1, q.hd, sizeof q.hd); for (int c = 0; c < NC; c++) if (has(colors, c)) { for (int i = 0; i < HP; i++) m.g1[i][c] = 0; m.g1[row][c] = stock(q, 1, c); } }
        else for (int o = 0; o < s.n; o++) if (o != me && hSpace(q) >= t.count - have && out.n < 150) {
          uint8_t took[HP][NC] = {}; int k = t.count - have, cost = 0;
          for (int i = 0; i < FP && k; i++) for (int c = 0; c < NC; c++) if (has(colors, c)) { int n = std::min<int>(k, s.p[o].fd[i][c]); took[i][c] = n; k -= n; cost += n * fprice(i); }
          if (k || cost > q.cash) continue;
          Move& m = out.add(M_FBUY); m.a = o; memcpy(m.g1, took, FP * NC); memcpy(m.g2, q.hd, sizeof q.hd);
          for (int c = 0; c < NC; c++) if (has(colors, c)) {
            int all = stock(q, 1, c); for (int i = 0; i < FP; i++) all += took[i][c];
            for (int i = 0; i < HP; i++) m.g2[i][c] = 0;
            m.g2[row][c] = all;
          }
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
      for (int c = 0; c < NC; c++) if (has(colors & ~q.fac, c) && q.nfac < MAX_FAC && FAC_COST[q.nfac] <= q.cash && s.supFac[c]) out.add(M_BUILD_F).a = c;   // fall through
    case D_RUSH:
      if ((q.fac & colors) && !s.produced && q.cash >= WAGE) produceMoves(s, me, mind.fPrice - 1, out);
      break;
    case D_SHIP:
      if (!cargoOf(q, colors)) break;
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
}
// Moves that keep a promise now. Returns false if none does. `opener` is then a move that prepares one, if there is any.
inline bool dutyMoves(const State& s, const Mind& mind, const Term& whole, MoveList& out, Move* opener, bool* canOpen) {
  const int me = mind.me, from = out.n; Term t = whole; *canOpen = false;
  if (t.deed == D_BUY) {                                   // what there is now, the rest later
    const PlayerS &q = s.p[me], &o = s.p[t.seat];
    const int most = std::max(std::min<int>(hSpace(q), stockOf(o, 0, t.colors, t.price)), std::min<int>(shipSpace(q), stockOf(o, 1, t.colors, t.price)));
    if (most > 0 && most < t.count) t.count = most;
  }
  waysTo(s, mind, t, t.colors, out, opener, canOpen);
  if ((t.colors & (t.colors - 1)) && t.deed != D_SHIP && t.deed != D_MAKE && t.deed != D_RUSH)       // of several colours, each alone too
    for (int c = 0; c < NC; c++) if (has(t.colors, c) && out.n < 130) waysTo(s, mind, t, 1 << c, out, opener, canOpen);
  Term one = t; if (t.deed == D_MAKE) one.count = 1;       // of several the next one
  int kept = from;                     // the ones that really do it
  for (int k = from; k < out.n; k++) {
    State a = s; apply(a, out.m[k]);
    bool good = did(one, moment(s), me, out.m[k], a) == 1;
    if (good && t.deed == D_RUSH) { good = false; for (int c = 0; c < NC; c++) good |= has(t.colors, c) && a.supply[c] < s.supply[c]; }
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
        if (x.deed == D_SHUN) { int n[NC]; const int seller = boughtFrom(list.m[i], s, me, n); ok = seller < 0 || !has(x.seat, seller); } }
      if (ok && (b < 0 || values[i] > values[b] + 1e-6f)) b = i;
    }
  if (b < 0) b = 0;
  if (list.m[b].type == M_LOAN || list.m[b].type == M_REPAY) { mem.loanTurn = s.turn; mem.loanMove = list.m[b].type; }
  return list.m[b];
}
