// Promises on the fast engine: did somebody keep one, which moves keep one, and what is a deal worth to every seat.
// did() and follow() mirror did() and Pact in harbor_sim/parley.py. lab/check_pacts.py compares them.
#pragma once
#include "policy.hpp"

enum Deed : int8_t { D_SELL, D_MAKE, D_BUY, D_SHIP, D_BID, D_PASS, D_SHUN, D_RUSH };
enum DutyState : int8_t { OPEN = -1, BROKEN = 0, KEPT = 1, VOID = 2 };

#pragma pack(push, 1)
struct Term { int8_t deed, color, side, price, seat, count, who, trade; };   // trade: buys what the duty before it puts on sale
struct Duty {                          // one half of a deal. `after`: the duty that must be kept before this one is due, or -1
  Term t; int16_t since; int8_t after, state;
  float chance;                        // how likely its owner means to keep it
};
#pragma pack(pop)
constexpr int MAX_DUTIES = 16;

inline int boughtFrom(const Move& m, const State& after, int who, int* n, int most = 99) {   // the seller, and how many of each colour for `most` or less
  int seller = -1, rows = HP, low = 2; const uint8_t* g = flat(m.g1);
  if (m.type == M_FBUY) { seller = m.a; rows = FP; low = 1; }
  else if (m.type == M_HBUY) seller = after.p[who].harb;
  else if (m.type == M_SAIL && m.c == 1) seller = m.b;
  if (seller >= 0) for (int c = 0; c < NC; c++) { n[c] = 0; for (int i = 0; i < rows && i + low <= most; i++) n[c] += g[i * NC + c]; }
  return seller;
}

// For PASS and SHUN: whether it breaks the promise. For BID -1 until the bids are open.
inline int did(const Term& t, int pendBefore, int actor, const Move& m, const State& after) {
  if (t.deed == D_BID) {
    if (pendBefore != P_BID || after.pend == P_BID || !after.dOn || after.deliverer != t.seat || t.who == t.seat) return -1;
    return after.bids[t.who] >= t.price;
  }
  if (actor != t.who) return 0;
  const PlayerS& q = after.p[t.who]; int n[NC] = {};
  switch (t.deed) {
    case D_SELL: {
      int k = 0;
      if (t.side == 0) { for (int i = 0; i < FP; i++) if (fprice(i) <= t.price) k += q.fd[i][t.color]; }
      else for (int i = 0; i < HP; i++) if (hprice(i) <= t.price) k += q.hd[i][t.color];
      return k >= t.count;
    }
    case D_MAKE: if (m.type == M_BUILD_F && m.a == t.color) return 1;   // fall through
    case D_RUSH: return m.type == M_PRODUCE && (q.fac >> t.color & 1);
    case D_SHIP: return m.type == M_SAIL && m.a == ISLAND && q.cargo[t.color] > 0;
    case D_PASS: return m.type == M_START || m.type == M_RAISE;
    case D_SHUN: return boughtFrom(m, after, t.who, n) == t.seat && n[0] + n[1] + n[2] + n[3] + n[4] > 0;
    case D_BUY: return boughtFrom(m, after, t.who, n, t.price) == t.seat && n[t.color] >= t.count;
  }
  return 0;
}

inline bool forSale(const PlayerS& q, const Term& t) {     // whether the goods of a sale are still there, at the agreed price
  int f = 0, h = 0;
  for (int i = 0; i < FP; i++) if (fprice(i) <= t.price) f += q.fd[i][t.color];
  for (int i = 0; i < HP; i++) if (hprice(i) <= t.price) h += q.hd[i][t.color];
  return f >= t.count || h >= t.count;
}
inline bool due(const Duty* d, int k) { return d[k].state == OPEN && (d[k].after < 0 || d[d[k].after].state == KEPT); }

// Later duties come after the ones they wait for, so going backwards one move never settles both halves.
inline void follow(Duty* d, int nd, int turn, int pendBefore, int actor, const Move& m, const State& after) {
  for (int k = nd - 1; k >= 0; k--) {
    const Term& t = d[k].t;
    if (t.trade && d[k].state == OPEN && d[d[k].after].state == OPEN && did(t, pendBefore, actor, m, after) == 1) {
      d[k].state = d[d[k].after].state = KEPT; k = d[k].after; continue;      // sold already, so both did their part
    }
    if (!due(d, k)) continue;
    const bool ends = actor == t.who && (m.type == M_END || after.turn > turn || after.over), last = ends && turn > d[k].since;
    int done = did(t, pendBefore, actor, m, after), state = OPEN;
    if (t.deed == D_SELL) done = done && ends;                    // what is on show once the seller is done
    if (t.deed == D_PASS || t.deed == D_SHUN) state = done ? BROKEN : last ? KEPT : OPEN;
    else if (t.deed == D_BID) state = done;
    else state = done ? KEPT : last ? (t.deed == D_BUY && !forSale(after.p[t.seat], t) ? VOID : BROKEN) : OPEN;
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
  int kept = from;                     // the ones that really do it
  for (int k = from; k < out.n; k++) {
    State a = s; apply(a, out.m[k]);
    bool good = did(t, s.pend, me, out.m[k], a) == 1;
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
      if (x.deed != D_BID || x.seat != s.deliverer || m.amt >= x.price) continue;
      if (q.cash >= x.price) { m.amt = x.price; m.loans = 0; } else if (canLoan(s, me) && q.cash + LOAN >= x.price) { m.amt = x.price; m.loans = 1; } }
    return m;
  }
  Memory& mem = t.mem[me]; remember(s, mem, me); Mind mind(s, t, me);
  MoveList list; policyMoves(s, mind, list); const int base = list.n; Move opener, open; bool canOpen = false, any = false;
  for (int j = 0; j < k; j++) {
    const Term& x = d[mine[j]].t;
    if (x.deed == D_BID || x.deed == D_PASS || x.deed == D_SHUN || list.n > 120 || (x.deed == D_SELL && onShow(s, x))) continue;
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
        if (x.deed == D_SELL && ok && onShow(s, x)) { State a = s; apply(a, list.m[i]); ok = onShow(a, x); }
        if (x.deed == D_SHUN) { int n[NC]; ok = boughtFrom(list.m[i], s, me, n) != x.seat; } }
      if (ok && (b < 0 || values[i] > values[b] + 1e-6f)) b = i;
    }
  if (b < 0) b = 0;
  if (list.m[b].type == M_LOAN || list.m[b].type == M_REPAY) { mem.loanTurn = s.turn; mem.loanMove = list.m[b].type; }
  return list.m[b];
}
