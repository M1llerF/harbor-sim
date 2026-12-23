// A fast one-ply player: it lists sensible moves, applies each to a copy, and keeps the one whose
// position it values most. The valuation is agents/heuristic.py's, so its tuned parameter sets carry
// over; the cargo choice, the end-of-game check and the noise are new. Playouts use it for every seat.
#pragma once
#include "engine.hpp"
#include <cmath>

struct Rng {
  uint64_t s;
  explicit Rng(uint64_t seed = 1) : s(seed) {}
  uint64_t next() { uint64_t z = (s += 0x9E3779B97F4A7C15ull); z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull; z = (z ^ (z >> 27)) * 0x94D049BB133111EBull; return z ^ (z >> 31); }
  double uni() { return (next() >> 11) * (1.0 / 9007199254740992.0); }
  int below(int n) { return (int)(((next() >> 32) * (uint64_t)n) >> 32); }
};

struct Params {   // the order of HeuristicParams' fields, then our own
  float factoryPrice, harborPrice, bidFraction, runoffFraction, bidLoanMargin, factoryValue, warehouseValue, loanCost,
      cashReserve, reserveBonus, bankWinChance, bankContainerValue, expectedBid, shipDiscount, deliveryCost, dockCost,
      factoryShare, harborShare, horizon, opponentWeight, progressValue, stallUrgency, leadWeight;
  float endCheck;   // > 0: refuse to end a game we expect to lose, end one we lead by this many dollars
  float noise;      // standard deviation, in dollars, of the noise on each candidate's value
  float bidNoise;   // relative spread of our delivery bids
};
constexpr int NPARAMS = sizeof(Params) / sizeof(float);

typedef float Belief[MAXP][5];       // belief[seat][card]: how likely a seat holds each scoring card

struct Memory {                      // what a simulated player remembers between its decisions
  int stagnant = 0, seenTurn = 0, seenSupply = -1, loanTurn = 0, loanMove = -1;
};

struct Table {                       // everything a playout needs besides the state
  Params par[MAXP];
  Belief bel[MAXP];                  // bel[viewer][seat][card]
  Memory mem[MAXP];
};

inline void uniformBelief(const State& s, int viewer, Belief& b) {
  for (int i = 0; i < s.n; i++) for (int c = 0; c < 5; c++)
    b[i][c] = i == viewer ? (c == s.p[i].card) : (c == s.p[viewer].card ? 0.f : 0.25f);
}

inline float remainingShare(const State& s) {
  int a = 99, b = 99;
  for (int c = 0; c < NC; c++) { int v = s.supply[c]; if (v < a) { b = a; a = v; } else if (v < b) b = v; }
  return (a + b) / (2.f * s.total);
}
inline float diminishing(int extra) { return 2 * (1 - 1.f / (1 << extra)); }
inline int nearest(float target, int lo, int hi) { int v = (int)std::floor(target); if (target - v > 0.5f) v++; return std::min(hi, std::max(lo, v)); }

struct Mind {                        // one player's view of one decision
  const Table& t; const Params& p; const Belief& bel; int me; const Memory& mem;
  float left, lead = 0;
  int own = -1;                      // our card, when we know it
  bool blind = false;                // the rivals' cards are equally likely: a two-lookup average
  int fPrice, hPrice;
  struct Cached { uint32_t key; float worth; };
  mutable Cached cache[64];
  mutable uint8_t islKey[MAXP][NC]; mutable float islVal[MAXP]; mutable bool islSet[MAXP] = {};

  Mind(const State& s, const Table& table, int seat)
      : t(table), p(table.par[seat]), bel(table.bel[seat]), me(seat), mem(table.mem[seat]) {
    for (auto& c : cache) c.key = 0xFFFFFFFF;
    for (int c = 0; c < 5; c++) if (bel[me][c] > .99f) own = c;
    if (own >= 0) { blind = true; for (int i = 0; i < s.n && blind; i++) if (i != me) for (int c = 0; c < 5; c++) if (c != own && bel[i][c] != 0.25f) { blind = false; break; } }
    left = remainingShare(s);
    fPrice = nearest(p.factoryPrice, 1, 4); hPrice = nearest(p.harborPrice, 2, 6);
    float best = -1e9;
    for (int i = 0; i < s.n; i++) if (i != me) best = std::max(best, rough(s, i));
    lead = std::max(0.f, rough(s, me) - best);
  }

  float islandAvg(int seat, const uint8_t* n) const {
    if (seat == me && own >= 0) return islandValue(own, n);
    if (blind) { int x = islandIndex(n); if (x >= 0) return 0.25f * (ISL_ALL[x] - ISL[own][x]); }
    float v = 0;
    for (int c = 0; c < 5; c++) if (bel[seat][c] > 0.003f) v += bel[seat][c] * islandValue(c, n);
    return v;
  }
  float islandNow(const State& s, int seat) const {
    if (!islSet[seat] || memcmp(islKey[seat], s.p[seat].island, NC)) {
      memcpy(islKey[seat], s.p[seat].island, NC); islVal[seat] = islandAvg(seat, s.p[seat].island); islSet[seat] = true;
    }
    return islVal[seat];
  }
  float gain(const State& s, int seat, const uint8_t* cargo) const {
    uint8_t after[NC]; for (int c = 0; c < NC; c++) after[c] = s.p[seat].island[c] + cargo[c];
    return islandAvg(seat, after) - islandNow(s, seat);
  }
  float funds(const State& s, int i) const { return s.p[i].cash + (canLoan(s, i) ? LOAN : 0); }

  float rough(const State& s, int i) const {
    const PlayerS& q = s.p[i];
    return q.cash - LOAN_PENALTY * q.loans + islandNow(s, i) + 3 * (sum5(q.cargo) + sum5(q.hold)) + 2 * hStored(q) + fStored(q);
  }
  float late(const State& s) const { return endTriggered(s) || s.over ? 0.f : std::min(1.f, left / p.horizon); }
  static float unit(float price, float share, float leftover, float lt) { return lt * share * price + (1 - lt) * leftover; }
  float holdingUnit(float lt) const { return lt * p.bankContainerValue + (1 - lt) * 3; }

  // Expected cash (or island value bought out) from delivering this cargo now.
  float proceeds(const State& s, const uint8_t* cargo) const {
    float own = gain(s, me, cargo), top = 0;
    for (int i = 0; i < s.n; i++) if (i != me) {
      float f = funds(s, i);
      if (f > top) top = std::max(top, std::min(p.expectedBid * gain(s, i, cargo), f));
    }
    return std::max(2 * top, own - top);
  }
  float cargoWorth(const State& s, const uint8_t* cargo, float lt) const {
    int n = sum5(cargo);
    if (!n) return 0;
    uint32_t key = 0; for (int c = 0; c < NC; c++) key = key * 8 + cargo[c];
    Cached& slot = cache[(key * 2654435761u) >> 26];
    float worth;
    if (slot.key == key) worth = slot.worth;
    else {
      worth = proceeds(s, cargo);
      if (n < SHIP_CAP) {
        uint8_t full[NC]; memcpy(full, cargo, NC);
        for (int k = n; k < SHIP_CAP; k++) { int least = 0; for (int c = 1; c < NC; c++) if (full[c] < full[least]) least = c; full[least]++; }
        worth = std::max(worth, proceeds(s, full) * n / SHIP_CAP);
      }
      slot = {key, worth};
    }
    return lt * (p.shipDiscount * worth - p.deliveryCost) + (1 - lt) * 3 * n;
  }
  float stock(const void* grid, int rows, int base, float share, float leftover, float lt) const {
    float v = 0;
    for (int i = 0; i < rows; i++) if (int n = sum5(flat(grid) + i * NC)) v += n * unit(i + base, share, leftover, lt);
    return v;
  }
  float ownValue(const State& s) const {
    const PlayerS& q = s.p[me]; float lt = late(s);
    float v = q.cash + lt * p.reserveBonus * std::min<float>(q.cash, p.cashReserve) - q.loans * (LOAN_PENALTY + p.loanCost * left)
        + islandNow(s, me);
    if (q.loc != OCEAN) v -= lt * p.dockCost;
    v += s.dOn && s.deliverer == me ? proceeds(s, q.cargo) : cargoWorth(s, q.cargo, lt);
    v += sum5(q.hold) * holdingUnit(lt) + stock(q.hd, HP, 2, p.harborShare, 2, lt) + stock(q.fd, FP, 1, p.factoryShare, 0, lt);
    v += left * (p.factoryValue * diminishing(q.nfac - 1) + p.warehouseValue * diminishing(q.wh - 1));
    float win = endTriggered(s) ? 1.f : p.bankWinChance;
    if (s.aOn[0] && s.aWho[0] == me) v += win * sum5(s.conLot[s.aLot[0]]) * holdingUnit(lt) + (1 - win) * s.aCash;
    if (s.aOn[1] && s.aWho[1] == me)
      v += win * s.cashLot[s.aLot[1]] + (1 - win) * (sum5(s.aF) * unit(p.factoryPrice, p.factoryShare, 0, lt)
                                                     + sum5(s.aH) * unit(p.harborPrice, p.harborShare, 2, lt));
    return v;
  }
  float progress(const State& s) const {
    if (endTriggered(s) || s.over) return 1;
    int a = 0, b = -1;
    for (int c = 1; c < NC; c++) { if (s.supply[c] < s.supply[a]) { b = a; a = c; } else if (b < 0 || s.supply[c] < s.supply[b]) b = c; }
    const PlayerS& q = s.p[me];
    int can = (q.fac >> a & 1 && s.supply[a]) + (q.fac >> b & 1 && s.supply[b]);
    float needed = s.supply[a] + s.supply[b] - std::min(fSpace(q), can) / 2.f;
    return 1 - std::max(0.f, needed) / (2.f * s.total);
  }
  float value(const State& s) const {
    float rivals = 0;
    for (int i = 0; i < s.n; i++) if (i != me) rivals += rough(s, i);
    bool ending = endTriggered(s) || s.over;
    float v = ownValue(s) - p.opponentWeight * rivals / (s.n - 1) + (p.progressValue + p.leadWeight * lead) * progress(s)
        + (ending ? p.leadWeight * lead : 0);
    if (mem.stagnant) v += p.stallUrgency * mem.stagnant * (1 - sum5(s.supply) / (float)(NC * s.total));
    return v;
  }
  // Our lead, in dollars, once a finished game is counted; rivals' islands at their expected value.
  float finalLead(const State& s) const {
    float best = -1e9;
    auto score = [&](int i) { const PlayerS& q = s.p[i]; return q.cash + islandNow(s, i) - LOAN_PENALTY * q.loans + 3 * (sum5(q.cargo) + sum5(q.hold)) + 2 * hStored(q); };
    for (int i = 0; i < s.n; i++) if (i != me) best = std::max(best, score(i));
    return score(me) - best;
  }
};

// ---- move building ------------------------------------------------------------------------------
struct MoveList {
  Move m[160]; int n = 0;
  Move& add(uint8_t type) { Move& x = m[n < 160 ? n++ : 159]; memset(&x, 0, sizeof x); x.type = type; if (type == M_SAIL) x.b = -1; return x; }
};
inline void gatherAt(void* out, const void* grid, int rows, int row) {   // a whole district at one price
  uint8_t* o = static_cast<uint8_t*>(out);
  for (int i = 0; i < rows; i++) for (int c = 0; c < NC; c++) o[row * NC + c] += flat(grid)[i * NC + c];
}
inline float mispricing(const void* grid, int rows, int base, float target) {
  float v = 0;
  for (int i = 0; i < rows; i++) v += sum5(flat(grid) + i * NC) * std::fabs(i + base - target);
  return v;
}

// Adds, for one harbor, the purchase that greedily takes the container worth most over its price,
// at its best length, and one shorter when that is nearly as good.
inline void harborCandidates(const State& s, const Mind& mind, int owner, bool docked, MoveList& out, float* gains, float lt) {
  const PlayerS &q = s.p[mind.me], &o = s.p[owner];
  uint8_t cargo[NC], avail[HP][NC], took[HP][NC] = {}; memcpy(cargo, q.cargo, NC); memcpy(avail, o.hd, sizeof avail);
  int space = shipSpace(q), cash = q.cash; float base = mind.cargoWorth(s, cargo, lt), spent = 0, bestGain = 0;
  uint8_t best[HP][NC] = {};
  for (int k = 0; k < space; k++) {
    float top = -1e9; int tc = -1, ti = -1;
    for (int c = 0; c < NC; c++) for (int i = 0; i < HP; i++) if (avail[i][c]) {
      if (hprice(i) > cash) break;
      cargo[c]++; float g = mind.cargoWorth(s, cargo, lt) - hprice(i); cargo[c]--;
      if (g > top) { top = g; tc = c; ti = i; }
      break;
    }
    if (tc < 0) break;
    cargo[tc]++; avail[ti][tc]--; took[ti][tc]++; cash -= hprice(ti); spent += hprice(ti);
    float g = mind.cargoWorth(s, cargo, lt) - base - spent;
    if (g > bestGain) { bestGain = g; memcpy(best, took, sizeof best); }
  }
  if (bestGain <= 0) return;
  gains[out.n] = bestGain;
  Move& m = out.add(docked ? M_HBUY : M_SAIL);
  if (!docked) { m.a = HARBOR; m.b = owner; m.c = 1; }
  memcpy(m.g1, best, sizeof best);
}

inline void loadCandidate(const State& s, const Mind& mind, bool docked, MoveList& out, float* gains, float lt) {
  const PlayerS& q = s.p[mind.me];
  uint8_t cargo[NC], took[NC] = {}, best[NC] = {}; memcpy(cargo, q.cargo, NC);
  int space = shipSpace(q); float base = mind.cargoWorth(s, cargo, lt), bestGain = 0, unit = mind.holdingUnit(lt);
  for (int k = 0; k < space; k++) {
    float top = -1e9; int tc = -1;
    for (int c = 0; c < NC; c++) if (q.hold[c] > took[c]) { cargo[c]++; float g = mind.cargoWorth(s, cargo, lt); cargo[c]--; if (g > top) { top = g; tc = c; } }
    if (tc < 0) break;
    cargo[tc]++; took[tc]++;
    float g = mind.cargoWorth(s, cargo, lt) - base - (k + 1) * unit;
    if (g > bestGain) { bestGain = g; memcpy(best, took, NC); }
  }
  if (bestGain <= 0) return;
  gains[out.n] = bestGain;
  Move& m = out.add(docked ? M_LOAD : M_SAIL);
  if (!docked) { m.a = BANK; m.c = 2; }
  memcpy(m.bag, best, NC);
}

// The cheapest `size` containers of our own stock as a Bank bid, from one district first.
inline bool containerBid(const PlayerS& q, int size, bool factoryFirst, Move& m) {
  if (fStored(q) + hStored(q) < size) return false;
  auto take = [&](const void* grid, int rows, void* out, int k) {
    for (int i = 0; i < rows * NC && k > 0; i++) { int n = std::min<int>(k, flat(grid)[i]); static_cast<uint8_t*>(out)[i] = n; k -= n; }
  };
  int first = std::min(size, factoryFirst ? fStored(q) : hStored(q));
  take(q.fd, FP, m.g1, factoryFirst ? first : size - first);
  take(q.hd, HP, m.g2, factoryFirst ? size - first : first);
  return true;
}

inline void keepTop(MoveList& out, float* gains, int from, int count) {   // keep the best `count` of out[from..]
  int n = out.n - from;
  for (int i = 0; i < std::min(n, count); i++) {
    int b = i; for (int j = i + 1; j < n; j++) if (gains[from + j] > gains[from + b]) b = j;
    if (b != i) { std::swap(out.m[from + i], out.m[from + b]); std::swap(gains[from + i], gains[from + b]); }
  }
  out.n = from + std::min(n, count);
  while (out.n > from && gains[out.n - 1] <= 0) out.n--;
}

inline void bankCandidates(const State& s, const Mind& mind, MoveList& out, float* gains, float lt) {
  if (!canCallBank(s)) return;
  const PlayerS& q = s.p[mind.me]; const Params& p = mind.p;
  static const int steps[6] = {0, 1, 2, 3, 5, 8};
  auto cash = [&](int type, int lot, int low) {
    float prize = sum5(s.conLot[lot]) * mind.holdingUnit(lt);
    for (int k : steps) { int amt = low + k; if (amt > q.cash) break; float g = p.bankWinChance * (prize - amt); if (g <= 0) break;
      gains[out.n] = g; Move& m = out.add(type); m.a = type == M_START ? lot : 0; m.c = 0; m.amt = amt; }
  };
  auto goods = [&](int type, int lot, int size) {
    if (s.cashLot[lot] <= 0) return;
    for (int first = 1; first >= 0; first--) {
      Move tmp; memset(&tmp, 0, sizeof tmp);
      if (!containerBid(q, size, first, tmp)) return;
      float cost = mind.stock(tmp.g1, FP, 1, p.factoryShare, 0, lt) + mind.stock(tmp.g2, HP, 2, p.harborShare, 2, lt);
      float g = p.bankWinChance * (s.cashLot[lot] - cost);
      if (g <= 0) continue;
      gains[out.n] = g; Move& m = out.add(type); m = tmp; m.type = type; m.a = type == M_START ? lot : 0; m.c = 1;
    }
  };
  if (s.tokens > 0) {
    if (!s.aOn[0]) for (int l = 0; l < LOTS; l++) if (sum5(s.conLot[l])) cash(M_START, l, 1);
    if (!s.aOn[1]) for (int l = 0; l < LOTS; l++) for (int size = 1; size <= 3; size++) goods(M_START, l, size);
  }
  if (s.aOn[0] && s.aWho[0] != mind.me) cash(M_RAISE, s.aLot[0], s.aCash + 1);
  if (s.aOn[1] && s.aWho[1] != mind.me) goods(M_RAISE, s.aLot[1], auctionSize(s, 1) + 1);
}

// Production: every choice of colours when storage is short, everything at price index `row`.
inline void produceMoves(const State& s, int me, int row, MoveList& out) {
  const PlayerS& q = s.p[me];
  int can = 0; for (int c = 0; c < NC; c++) if ((q.fac >> c & 1) && s.supply[c]) can |= 1 << c;
  int size = std::min(fSpace(q), __builtin_popcount(can));
  for (int set = can;; set = (set - 1) & can) {
    if (__builtin_popcount(set) == size) {
      bool ok = true;
      if (s.called) { int z = 0; for (int c = 0; c < NC; c++) z += s.supply[c] - (set >> c & 1) <= 0; ok = z < 2; }
      if (ok) { Move& m = out.add(M_PRODUCE); gatherAt(m.g1, q.fd, FP, row); for (int c = 0; c < NC; c++) m.g1[row][c] += set >> c & 1; }
    }
    if (!set) break;
  }
}

// Purchases from one factory district: cheapest first (all colours, then each colour), at each length.
template <class Keep> inline void factoryRuns(const State& s, int me, int seller, Keep keep) {
  const PlayerS &q = s.p[me], &o = s.p[seller];
  int room = hSpace(q); if (room <= 0) return;
  for (int run = -1; run < NC; run++) {
    uint8_t took[FP][NC] = {}; int k = 0, cost = 0; bool stop = false;
    if (run >= 0) { int kinds = 0; for (int c = 0; c < NC; c++) { int z = 0; for (int i = 0; i < FP; i++) z += o.fd[i][c]; kinds += z > 0; } if (kinds < 2) break; }
    for (int i = 0; i < FP && !stop; i++) for (int c = 0; c < NC && !stop; c++) {
      if (run >= 0 && c != run) continue;
      for (int j = 0; j < o.fd[i][c]; j++) {
        cost += fprice(i);
        if (k == room || cost > q.cash) { stop = true; break; }
        took[i][c]++; k++; keep(took, k, cost);
      }
    }
  }
}

inline void policyMoves(const State& s, const Mind& mind, MoveList& out) {
  const int me = mind.me; const PlayerS& q = s.p[me]; const Params& p = mind.p;
  float gains[160]; const float lt = mind.late(s);
  out.add(M_END);
  bool act = s.used < ACTIONS;
  bool noLoan = mind.mem.loanTurn == s.turn && mind.mem.loanMove == M_REPAY, noRepay = mind.mem.loanTurn == s.turn && mind.mem.loanMove == M_LOAN;
  if (canRepay(s, me) && !noRepay) out.add(M_REPAY);
  if (!act) return;
  if (canLoan(s, me) && !noLoan) out.add(M_LOAN);
  if (q.nfac < MAX_FAC && FAC_COST[q.nfac] <= q.cash) {   // the colour fewest rivals make, and the scarcest
    int a = -1, b = -1, ka = 1 << 30, kb = 1 << 30;
    for (int c = 0; c < NC; c++) if (!(q.fac >> c & 1) && s.supFac[c]) {
      int rivals = 0; for (int i = 0; i < s.n; i++) rivals += i != me && (s.p[i].fac >> c & 1);
      int x = rivals * 64 - s.supply[c], y = s.supply[c] ? s.supply[c] : 1000;
      if (x < ka) { ka = x; a = c; } if (y < kb) { kb = y; b = c; }
    }
    if (a >= 0) out.add(M_BUILD_F).a = a;
    if (b >= 0 && b != a) out.add(M_BUILD_F).a = b;
  }
  if (q.wh < MAX_WH && s.supWh && WH_COST[q.wh] <= q.cash) out.add(M_BUILD_W);
  if (!s.produced && q.cash >= WAGE) produceMoves(s, me, mind.fPrice - 1, out);
  if (mispricing(q.fd, FP, 1, mind.fPrice) > 0.01f) { Move& m = out.add(M_REPRICE); gatherAt(m.g1, q.fd, FP, mind.fPrice - 1); }
  if (mispricing(q.hd, HP, 2, mind.hPrice) > 0.01f) { Move& m = out.add(M_REPRICE); m.a = 1; gatherAt(m.g1, q.hd, HP, mind.hPrice - 2); }
  int from = out.n; float unit = Mind::unit(p.harborPrice, p.harborShare, 2, lt);
  for (int o = 0; o < s.n; o++) if (o != me)
    factoryRuns(s, me, o, [&](const uint8_t (*took)[NC], int k, int cost) {
      float g = k * unit - cost; if (g <= 0 || out.n > 120) return;
      gains[out.n] = g; Move& m = out.add(M_FBUY); m.a = o; memcpy(m.g1, took, FP * NC);
      gatherAt(m.g2, q.hd, HP, mind.hPrice - 2); gatherAt(m.g2, took, FP, mind.hPrice - 2);
    });
  keepTop(out, gains, from, 3);
  from = out.n;
  if (q.loc == OCEAN) {
    if (shipSpace(q)) {
      for (int o = 0; o < s.n; o++) if (o != me) harborCandidates(s, mind, o, false, out, gains, lt);
      loadCandidate(s, mind, false, out, gains, lt);
    }
  } else if (shipSpace(q)) {
    if (q.loc == HARBOR) harborCandidates(s, mind, q.harb, true, out, gains, lt);
    if (q.loc == BANK) loadCandidate(s, mind, true, out, gains, lt);
  }
  keepTop(out, gains, from, 3);
  if (q.loc != OCEAN) out.add(M_SAIL).a = OCEAN;
  else if (sum5(q.cargo)) out.add(M_SAIL).a = ISLAND;
  from = out.n;
  bankCandidates(s, mind, out, gains, lt);
  keepTop(out, gains, from, 2);
}

inline double gauss(Rng& r) { return std::sqrt(-2 * std::log(r.uni() + 1e-300)) * std::cos(6.283185307179586 * r.uni()); }

inline Move policyBid(const State& s, const Mind& mind, Rng& rng) {
  const Params& p = mind.p; const PlayerS& q = s.p[mind.me];
  float worth = mind.gain(s, mind.me, s.p[s.deliverer].cargo);
  float f = s.runoff ? p.runoffFraction : p.bidFraction;
  if (p.bidNoise > 0) f *= std::max(0.0, 1 + p.bidNoise * gauss(rng));
  int budget = std::max(0, (int)(f * worth) - (s.runoff ? s.bids[mind.me] : 0));
  Move m; memset(&m, 0, sizeof m); m.type = M_BID;
  if (budget > q.cash && budget - q.cash >= p.bidLoanMargin && canLoan(s, mind.me)) { m.loans = 1; m.amt = std::min(budget, q.cash + LOAN); }
  else m.amt = std::min<int>(budget, q.cash);
  return m;
}

// The forced or low-stakes decisions: reshelving, placing Bank payments, seizing.
inline Move policyChore(const State& s, const Mind& mind) {
  Move m; memset(&m, 0, sizeof m);
  const PlayerS& q = s.p[mind.me];
  if (s.pend == P_RESHELVE) {
    m.type = M_RESHELVE;
    gatherAt(m.g1, q.fd, FP, mind.fPrice - 1); gatherAt(m.g2, q.hd, HP, mind.hPrice - 2);
    for (int c = 0; c < NC; c++) { m.g1[mind.fPrice - 1][c] += s.bagF[c]; m.g2[mind.hPrice - 2][c] += s.bagH[c]; }
  } else if (s.pend == P_PLACE) {
    m.type = M_PLACE; uint8_t* o = reinterpret_cast<uint8_t*>(m.g1);
    for (int c = 0; c < NC; c++) for (int k = 0; k < s.bagF[c]; k++) o[m.amt++] = c;
  } else {
    m.type = M_SEIZE; uint8_t* o = reinterpret_cast<uint8_t*>(m.g1);
    State t = s; SeizeItem it[25];
    for (int k = 0; k < s.count; k++) {
      int n = seizeItems(t, s.victim, it), b = 0; if (!n) break;
      for (int j = 1; j < n; j++) if (it[j].price > it[b].price) b = j;
      o[2 * k] = it[b].color; o[2 * k + 1] = it[b].price; m.amt++; seizeOne(t, s.victim, it[b], 0);
    }
  }
  return m;
}

inline void outcomeMoves(const State& s, MoveList& out) {
  for (int i = 0; i < s.n; i++) if (s.cands >> i & 1) out.add(M_ACCEPT).a = i;
  int shortfall = topBid(s) - s.p[s.deliverer].cash, loans = shortfall > 0 ? (shortfall + LOAN - 1) / LOAN : 0;
  if (canLoan(s, s.deliverer, loans)) out.add(M_BUYOUT).loans = loans;
}

inline void remember(const State& s, Memory& mem, int me) {   // counts our turns in which no supply left
  if (s.cur != me || s.turn == mem.seenTurn) return;
  int now = sum5(s.supply);
  mem.stagnant = now == mem.seenSupply ? mem.stagnant + 1 : 0; mem.seenTurn = s.turn; mem.seenSupply = now;
}

// Values every candidate; values[] in dollars. Moves that would end the game wrongly get -1e6.
inline void valueMoves(const State& s, const Mind& mind, const MoveList& list, float* values, Rng& rng) {
  const Params& p = mind.p;
  float here = mind.value(s), effect = 0;
  bool hasEnd = list.n && list.m[0].type == M_END;
  if (hasEnd) { State e = s; apply(e, list.m[0]); effect = mind.value(e) - here; }
  int losing = 0;
  for (int k = 0; k < list.n; k++) {
    if (list.m[k].type == M_END) { values[k] = here; }
    else {
      State a = s; apply(a, list.m[k]);
      values[k] = mind.value(a);
      if (a.cur != mind.me || a.over) values[k] -= effect;
      if (p.endCheck > 0 && (a.over || (endTriggered(a) && a.pend == P_ACTION && a.cur == mind.me)) && list.m[k].type != M_LOAN && list.m[k].type != M_REPAY) {
        if (!a.over) { Move e; memset(&e, 0, sizeof e); e.type = M_END; apply(a, e); }
        float lead = mind.finalLead(a);
        if (lead > p.endCheck) values[k] += 1e4 + lead;
        else if (lead < 0 && s.turn < 300 && !endTriggered(s)) { values[k] -= 1e6; losing++; }
      }
    }
    if (p.noise > 0) values[k] += p.noise * gauss(rng);
  }
}

inline Move policyMove(const State& s, Table& t, Rng& rng) {
  const int me = s.actor; Memory& mem = t.mem[me];
  remember(s, mem, me);
  Mind mind(s, t, me);
  if (s.pend == P_BID || s.pend == P_RUNOFF) return policyBid(s, mind, rng);
  if (s.pend >= P_RESHELVE) return policyChore(s, mind);
  MoveList list;
  if (s.pend == P_OUTCOME) outcomeMoves(s, list); else policyMoves(s, mind, list);
  if (list.n == 1) return list.m[0];
  float values[160]; valueMoves(s, mind, list, values, rng);
  int b = 0; for (int k = 1; k < list.n; k++) if (values[k] > values[b] + 1e-6f) b = k;
  if (list.m[b].type == M_LOAN || list.m[b].type == M_REPAY) { mem.loanTurn = s.turn; mem.loanMove = list.m[b].type; }
  return list.m[b];
}

inline int playOut(State& s, Table& t, Rng& rng, int maxTurn) {
  int k = 0;
  while (!s.over && s.turn <= maxTurn) { Move m = policyMove(s, t, rng); apply(s, m); k++; }
  return k;
}
