// What a player learns about its rivals during a game: which scoring card each one holds, and which of
// the known playing styles (parameter sets) each one resembles. Both are updated from every public move.
#pragma once
#include "policy.hpp"

inline void noteLoan(Memory& mem, const State& s, const Move& m) {
  if (m.type == M_LOAN || m.type == M_REPAY) { mem.loanTurn = s.turn; mem.loanMove = m.type; }
}

struct Population { const Params* sets; int count; };   // playing styles; set 0 also plays our own seat in playouts

struct CardBelief {                  // every deal of the unseen cards to the opponents, with its weight
  int me = 0, n = 0, deals = 0;
  uint8_t card[24][MAXP];
  double w[24];
  void init(const State& s, int seat) {
    me = seat; n = s.n; deals = 0;
    uint8_t pick[MAXP]; pick[me] = s.p[me].card;
    deal(0, 1 << pick[me], pick);
    for (int d = 0; d < deals; d++) w[d] = 1.0 / deals;
  }
  void deal(int seat, int used, uint8_t* pick) {
    if (seat == n) { memcpy(card[deals++], pick, MAXP); return; }
    if (seat == me) { deal(seat + 1, used, pick); return; }
    for (int c = 0; c < 5; c++) if (!(used >> c & 1)) { pick[seat] = c; deal(seat + 1, used | 1 << c, pick); }
  }
  void update(int seat, const double* likelihood) {
    double z = 0; for (int d = 0; d < deals; d++) z += w[d] *= likelihood[card[d][seat]];
    if (z <= 0) { for (int d = 0; d < deals; d++) w[d] = 1.0 / deals; return; }
    for (int d = 0; d < deals; d++) w[d] /= z;
  }
  void marginals(Belief& b) const {
    memset(b, 0, sizeof(Belief));
    for (int d = 0; d < deals; d++) for (int i = 0; i < n; i++) b[i][card[d][i]] += (float)w[d];
  }
  const uint8_t* sample(Rng& r) const {
    double u = r.uni(); int d = 0; while (d < deals - 1 && (u -= w[d]) > 0) d++;
    return card[d];
  }
};

// The plain model, without habits: a first-round delivery bid of `amount`, given the state just before the auction's bids: bidders offer a
// share f ~ U[lo, hi] of what the cargo adds to their island, as far as their cash goes, or something odd.
inline void bidLikelihood(const State& s, int bidder, int amount, double* out) {
  const double lo = 0.2, hi = 1.05, odd = 0.1;
  const PlayerS& q = s.p[bidder]; const uint8_t* cargo = s.p[s.deliverer].cargo;
  for (int c = 0; c < 5; c++) {
    uint8_t after[NC]; for (int k = 0; k < NC; k++) after[k] = q.island[k] + cargo[k];
    double worth = islandValue(c, after) - islandValue(c, q.island), p;
    if (worth <= 0) p = amount == 0;
    else {
      p = std::max(0.0, std::min(hi, (amount + 1) / worth) - std::max(lo, amount / worth)) / (hi - lo);
      if (amount >= q.cash) p += std::max(0.0, hi - std::max(lo, q.cash / worth)) / (hi - lo);
      p = std::min(1.0, p);
    }
    out[c] = (1 - odd) * p + odd / (q.cash + LOAN + 1);
  }
}

// How a player bids: a steady share of what the cargo adds to its island, more or less exactly. The share and
// the exactness are learnt along with the card, from first-round delivery bids: a habit seen once counts later.
struct BidHabit {
  static constexpr int SHARES = 10, SPREADS = 3;
  float w[SHARES][SPREADS][5];         // for each card, how likely each habit is
  static float prior(int f) {
    static const float P[SHARES] = {.5f, 1, 1.3f, 1.5f, 1.5f, 1.2f, 1, .8f, .5f, .3f};
    float z = 0; for (float x : P) z += x; return P[f] / (z * SPREADS);
  }
  void init() { for (int f = 0; f < SHARES; f++) for (int d = 0; d < SPREADS; d++) for (int c = 0; c < 5; c++) w[f][d][c] = prior(f); }

  // Learns from a bid of `amount`, given the state just before the auction's bids. out: how likely it was with each card.
  void learn(const State& s, int bidder, int amount, double* out) {
    static const double SHARE[SHARES] = {.1, .2, .3, .4, .5, .6, .7, .85, 1, 1.2}, SPREAD[SPREADS] = {.6, 1.6, 3.5};
    const double relative = 0.12, odd = 0.06, change = 0.03, below = 0.25;   // `below`: bids are rounded down a little
    const PlayerS& q = s.p[bidder]; const uint8_t* cargo = s.p[s.deliverer].cargo;
    const int top = std::max<int>(q.cash, amount);
    for (int c = 0; c < 5; c++) {
      uint8_t after[NC]; for (int k = 0; k < NC; k++) after[k] = q.island[k] + cargo[k];
      const double worth = islandValue(c, after) - islandValue(c, q.island);
      double z = 0;
      for (int f = 0; f < SHARES; f++) for (int d = 0; d < SPREADS; d++) {
        double p;
        if (worth <= 0) p = amount == 0 ? 0.82 : 0.18 * std::pow(0.5, amount - 1);
        else {
          const double wish = SHARE[f] * worth, sd = SPREAD[d] + relative * wish; double all = 0, hit = 0;
          for (int x = 0; x <= top; x++) {
            double e = std::exp(-std::abs(x - wish + below) / sd);
            if (x == top && amount <= q.cash) e += sd * (wish > top ? 1 : std::exp(-(top - wish) / sd));   // wishes above the purse end on it
            all += e; if (x == amount) hit = e;
          }
          p = hit / all;
        }
        z += w[f][d][c] *= (float)((1 - odd) * p + odd / (top + 1));
      }
      for (int f = 0; f < SHARES; f++) for (int d = 0; d < SPREADS; d++) w[f][d][c] = (float)((1 - change) * w[f][d][c] / z + change * prior(f));
      out[c] = z;
    }
  }
};

// Two moves that say the same about the player: prices and exact splits are ignored.
inline bool alike(const Move& a, const Move& b) {
  if (a.type != b.type || a.c != b.c) return false;
  auto colours = [](const void* g, int rows, int* n) { for (int c = 0; c < NC; c++) { n[c] = 0; for (int i = 0; i < rows; i++) n[c] += flat(g)[i * NC + c]; } };
  int x[NC], y[NC];
  switch (a.type) {
    case M_BUILD_F: case M_ACCEPT: return a.a == b.a;
    case M_FBUY: colours(a.g1, FP, x); colours(b.g1, FP, y); return a.a == b.a && !memcmp(x, y, sizeof x);
    case M_HBUY: colours(a.g1, HP, x); colours(b.g1, HP, y); return !memcmp(x, y, sizeof x);
    case M_SAIL: colours(a.g1, HP, x); colours(b.g1, HP, y); return a.a == b.a && a.b == b.b && !memcmp(x, y, sizeof x) && !memcmp(a.bag, b.bag, NC);
    case M_LOAD: return !memcmp(a.bag, b.bag, NC);
    case M_START: return a.a == b.a;
    case M_REPRICE: return a.a == b.a;
    default: return true;
  }
}

constexpr int MAX_STYLES = 48;
enum { E_NONE = -1, E_BID, E_OUTCOME, E_CARGO, E_OTHER };   // what kind of evidence a move is
struct Evidence { int kind; float fit[MAX_STYLES][5]; double generic[5]; };

inline bool loads(const Move& m) {   // containers for the ship: bought to be sold on, more often than to be kept
  return m.type == M_HBUY || m.type == M_LOAD || (m.type == M_SAIL && (gridTotal(m.g1, HP) || sum5(m.bag)));
}
// How far each kind of evidence is trusted: the power its likelihood is raised to. Fitted on 300 mixed games to the
// log loss of the true cards, checked on 300 others and on games against a person. What goes on a ship counts little:
// it is for the others to buy, and people choose it for reasons the policies don't have.
struct RivalConfig {
  float temperature = 3, odd = 0.3f, oddStyle = 0.15f, forget = 0.98f;
  float trust[4] = {1.25f, 1, 0.3f, 0.75f};              // by E_BID, E_OUTCOME, E_CARGO, E_OTHER
  bool habits = true, styles = true, cardsFromMoves = true, cards = true;
  static RivalConfig plain() { RivalConfig c; c.odd = 0.15f; for (float& t : c.trust) t = 1; c.habits = false; return c; }   // before habits
};

struct Rivals {
  CardBelief cards;
  int styles = 0;
  float weight[MAXP][MAX_STYLES];
  Memory mem[MAXP];
  BidHabit habit[MAXP];

  void init(const State& s, int seat, int count) {
    cards.init(s, seat); styles = std::min(count, MAX_STYLES);
    for (auto& row : weight) for (int k = 0; k < MAX_STYLES; k++) row[k] = k < styles ? 1.f / styles : 0;
    for (Memory& m : mem) m = Memory();
    for (BidHabit& h : habit) h.init();
  }
  int style(int seat, Rng& r) const {
    float u = (float)r.uni(); int k = 0; while (k < styles - 1 && (u -= weight[seat][k]) > 0) k++;
    return k;
  }

  void live(const State& s, int seat, const Move& m) { remember(s, mem[seat], seat); noteLoan(mem[seat], s, m); }

  // How well each style with each card explains `m`, played by `seat` in state `s`. A sealed bid is learnt
  // once it is revealed, from the state before the auction's first bid.
  Evidence evidence(const State& s, int seat, const Move& m, const Population& pop, float temperature) const {
    Evidence e; memset(&e, 0, sizeof e); e.kind = E_NONE;
    const bool bid = m.type == M_BID;
    if (bid ? s.runoff : (s.pend != P_ACTION && s.pend != P_OUTCOME)) return e;
    if (!bid && s.pend == P_ACTION && s.used >= ACTIONS) return e;
    e.kind = bid ? E_BID : s.pend == P_OUTCOME ? E_OUTCOME : loads(m) ? E_CARGO : E_OTHER;
    Belief now; cards.marginals(now);
    if (bid) bidLikelihood(s, seat, m.amt, e.generic);
    static thread_local Table t; t.mem[seat] = mem[seat]; Rng rng(1);
    for (int c = 0; c < 5; c++) {
      if (now[seat][c] < 1e-4f) continue;
      for (int i = 0; i < s.n; i++) for (int d = 0; d < 5; d++) t.bel[seat][i][d] = i == seat ? d == c : d == c ? 0.f : 0.25f;
      for (int k = 0; k < styles; k++) {
        t.par[seat] = pop.sets[k]; t.par[seat].noise = t.par[seat].bidNoise = 0;
        Mind mind(s, t, seat);
        if (bid) {
          int guess = policyBid(s, mind, rng).amt; float spread = 1 + 0.15f * guess;
          e.fit[k][c] = std::exp(-std::abs(guess - m.amt) / spread) / (2 * spread);
          continue;
        }
        MoveList list; if (s.pend == P_OUTCOME) outcomeMoves(s, list); else policyMoves(s, mind, list);
        float v[160]; valueMoves(s, mind, list, v, rng);
        float top = -1e9; for (int j = 0; j < list.n; j++) top = std::max(top, v[j]);
        float z = 0, hit = 0;
        for (int j = 0; j < list.n; j++) { float x = std::exp((v[j] - top) / temperature); z += x; if (alike(list.m[j], m)) hit += x; }
        e.fit[k][c] = hit / z;
      }
    }
    return e;
  }

  void observe(const State& s, int seat, const Move& m, const Population& pop, const RivalConfig& cfg) {
    if (seat == cards.me) return;
    live(s, seat, m);
    const Evidence e = evidence(s, seat, m, pop, cfg.temperature);
    if (e.kind == E_NONE) return;
    Belief now; cards.marginals(now);
    double usual[5]; memcpy(usual, e.generic, sizeof usual);   // how likely a bid is whatever the style
    if (e.kind == E_BID && cfg.habits) habit[seat].learn(s, seat, m.amt, usual);
    double byCard[5] = {0}; float like[MAX_STYLES][5];         // for the card, and for the style: each with its own doubt
    for (int c = 0; c < 5; c++) for (int k = 0; k < styles; k++) {
      auto mixed = [&](double other, float odd) { return e.kind == E_BID ? 0.5 * other + 0.5 * e.fit[k][c] : (1 - odd) * e.fit[k][c] + odd / 12; };
      const bool possible = now[seat][c] >= 1e-4f;
      if (possible) byCard[c] += weight[seat][k] * mixed(usual[c], cfg.odd);
      like[k][c] = possible ? (float)mixed(e.generic[c], cfg.oddStyle) : 0;
    }
    float total = 0;
    for (int k = 0; k < styles; k++) {
      float l = 0; for (int c = 0; c < 5; c++) l += now[seat][c] * like[k][c];
      total += weight[seat][k] = std::pow(weight[seat][k], cfg.forget) * l;   // old evidence fades, so a change of style shows
    }
    for (int k = 0; k < styles; k++) weight[seat][k] = cfg.styles && total > 0 ? weight[seat][k] / total : 1.f / styles;
    for (double& x : byCard) x = std::pow(x, cfg.trust[e.kind]);
    if (cfg.cards && (e.kind == E_BID || cfg.cardsFromMoves)) cards.update(seat, byCard);
  }
};
