// Root search: list wide candidates, sample worlds from the card belief, play every candidate out in
// the same worlds, and give the thinking time to the best ones (sequential halving).
#pragma once
#include "policy.hpp"
#include "net.hpp"
#include "rivals.hpp"
#include "talk.hpp"
#include <chrono>
#include <vector>

inline double now() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

// Root candidates.
inline bool sameMove(const Move& a, const Move& b) { return !memcmp(&a, &b, sizeof(Move)); }
inline void addUnique(std::vector<Move>& v, const Move& m) { for (const Move& x : v) if (sameMove(x, m)) return; v.push_back(m); }

inline void rootMoves(const State& s, const Mind& mind, int bidRoom, std::vector<Move>& out) {
  const int me = mind.me; const PlayerS& q = s.p[me];
  MoveList base;
  if (s.pend == P_OUTCOME) outcomeMoves(s, base);
  else if (s.pend == P_BID || s.pend == P_RUNOFF) {
    float worth = mind.gain(s, me, s.p[s.deliverer].cargo);
    int top = std::min<int>(q.cash, std::max(3 + bidRoom, (int)(1.1f * worth) + bidRoom - (s.runoff ? s.bids[me] : 0)));
    int step = top > 24 ? 2 : 1;
    for (int a = 0; a <= top; a += step) base.add(M_BID).amt = a;
    if (canLoan(s, me)) for (int a = q.cash + 1; a <= std::min<int>(q.cash + LOAN, (int)worth); a += 2) { Move& m = base.add(M_BID); m.amt = a; m.loans = 1; }
  } else if (s.pend >= P_RESHELVE) base.m[base.n++] = policyChore(s, mind);
  else policyMoves(s, mind, base);
  for (int k = 0; k < base.n; k++) addUnique(out, base.m[k]);
  if (s.pend != P_ACTION || s.used >= ACTIONS) return;

  MoveList more; float gains[160]; const float lt = mind.late(s);
  if (!s.produced && q.cash >= WAGE) for (int row = 0; row < FP; row++) produceMoves(s, me, row, more);
  if (fStored(q)) for (int row = 0; row < FP; row++) { Move& m = more.add(M_REPRICE); gatherAt(m.g1, q.fd, FP, row); if (!memcmp(m.g1, q.fd, sizeof q.fd)) more.n--; }
  if (hStored(q)) for (int row = 0; row < HP; row++) { Move& m = more.add(M_REPRICE); m.a = 1; gatherAt(m.g1, q.hd, HP, row); if (!memcmp(m.g1, q.hd, sizeof q.hd)) more.n--; }
  for (int k = 0; k < base.n; k++) if (base.m[k].type == M_FBUY)      // the good purchases at other harbor prices
    for (int row = 0; row < HP && more.n < 150; row++) {
      Move m = base.m[k]; memset(m.g2, 0, sizeof m.g2);
      gatherAt(m.g2, q.hd, HP, row); gatherAt(m.g2, m.g1, FP, row); more.m[more.n++] = m;
    }
  if (q.nfac < MAX_FAC && FAC_COST[q.nfac] <= q.cash)
    for (int c = 0; c < NC; c++) if (!(q.fac >> c & 1) && s.supFac[c] && more.n < 150) more.add(M_BUILD_F).a = c;
  for (int k = 0; k < more.n; k++) addUnique(out, more.m[k]);
  if (q.loc == OCEAN) {
    MoveList sail;
    for (int o = 0; o < s.n; o++) if (o != me) {
      if (shipSpace(q)) harborCandidates(s, mind, o, false, sail, gains, lt);
      Move& m = sail.add(M_SAIL); m.a = HARBOR; m.b = o;
    }
    for (int k = 0; k < sail.n; k++) addUnique(out, sail.m[k]);
  }
}

// Search.
struct SearchConfig {
  double seconds = 0.2;              // thinking time, ignored when sims > 0
  int sims = 0;                      // total playouts, for reproducible runs
  int arms = 16;                     // candidates kept after the one-ply screening
  int maxExtraTurns = 200;           // a playout longer than this counts as a loss for everyone
  float marginWeight = 0.002f;       // worth of a dollar of final margin, as win probability
  float priorWeight = 16;            // playouts the one-ply opinion counts for
  float priorSlope = 0.006f;         // win probability per dollar of one-ply value
  int horizon = 0;                   // > 0: stop a playout at the first turn start this many turns on, and
                                     // ask the value network (0: play to the end)
  int net = 0;                       // which loaded network
  int plans = 1;                     // how many styles (the population's first sets) we consider for our own future turns
  float explore = 0.25f;             // how eagerly plans that look worse are still tried
  int bidRoom = 1;                   // dollars above the cargo's worth to us now that we may still consider bidding
  float bidBoost = 0;                // raises every positive bid by this share
  float idleCost = 0.015f;           // win probability a pure price change must gain to be worth an action
};

constexpr int MAX_PLANS = 8;
struct Arm {                         // a move, and how it does under each plan for our later turns
  Move m; float prior; double sum = 0; int n = 0;
  double planSum[MAX_PLANS] = {}; int planN[MAX_PLANS] = {};
  double best(int* which = nullptr) const {   // the mean of the plan tried most: the one we would follow
    int b = 0; for (int k = 1; k < MAX_PLANS; k++) if (planN[k] > planN[b]) b = k;
    if (which) *which = b;
    return planN[b] ? planSum[b] / planN[b] : 0;
  }
  int pick(int plans, float explore) const {
    int b = 0; double top = -1e9, l = std::log(n + 1.0);
    for (int k = 0; k < plans; k++) { double u = planN[k] ? planSum[k] / planN[k] + explore * std::sqrt(l / planN[k]) : 1e6 - k; if (u > top) { top = u; b = k; } }
    return b;
  }
  void add(int plan, double v) { sum += v; n++; planSum[plan] += v; planN[plan]++; }
};
struct SearchResult { std::vector<Arm> arms; int best = 0, sims = 0; };

inline double outcome(const State& s, int me, float marginWeight) {
  if (!s.over) return 0;
  double w[MAXP]; winShares(s, w);
  int best = -100000; for (int i = 0; i < s.n; i++) if (i != me) best = std::max(best, finalScore(s, i).total);
  int margin = std::max(-60, std::min(60, finalScore(s, me).total - best));
  return w[me] + marginWeight * margin;
}

// Plays on until the game ends or, with a network, until a turn starts `horizon` turns after `from`.
struct Pacts {                       // the deals of one playout, who means to keep theirs, and who stays away from whoever crosses them
  Duty d[MAX_DUTIES]; bool live[MAX_DUTIES]; int n = 0; bool aware = false, cross[MAXP] = {};
  void draw(const float* react, int players, int me, Rng& w) { aware = react; if (react) for (int i = 0; i < players; i++) cross[i] = w.uni() < react[i] && i != me; }
  void crossed(uint32_t was, int turn, int actor, const State& after) {
    for (int k = 0, had = n; k < had; k++) if ((was >> k & 1) && d[k].state == OPEN && !partOf(d[k], actor) && !reachable(d[k].t, after)) {
      const int v = loser(d[k]); if (v >= 0 && cross[v] && n < MAX_DUTIES) { d[n] = keepsAway(v, actor, turn); live[n++] = true; }
    }
  }
};
inline void playMove(State& s, Table& t, Rng& rng, Pacts* p) {
  if (!p || !p->n) { Move m = policyMove(s, t, rng); apply(s, m); return; }
  Move m = honestMove(s, t, rng, p->d, p->n, p->live); const int turn = s.turn, before = moment(s), actor = s.actor;
  const uint32_t was = p->aware ? reach(p->d, p->n, s) : 0;
  apply(s, m); follow(p->d, p->n, turn, before, actor, m, s); if (was) p->crossed(was, turn, actor, s);
}
inline double rollout(State& s, Table& t, Rng& rng, int from, const SearchConfig& cfg, int me, Pacts* pacts = nullptr) {
  const bool cut = cfg.horizon > 0 && NETS[cfg.net][s.n].ready();
  while (!s.over && s.turn <= from + cfg.maxExtraTurns) {
    if (cut && s.turn >= from + cfg.horizon && s.pend == P_ACTION && s.used == 0) {
      float win[MAXP], margin[MAXP]; NETS[cfg.net][s.n].eval(s, win, margin);
      return win[me] + cfg.marginWeight * margin[me];
    }
    playMove(s, t, rng, pacts);
  }
  return outcome(s, me, cfg.marginWeight);
}

// The moves worth searching here, best one-ply opinion first. The prior is dollars below the best.
inline std::vector<Arm> screen(const State& s, Table& t, int me, int keep, int bidRoom, Rng& rng) {
  Mind mind(s, t, me); std::vector<Move> moves; std::vector<Arm> out;
  rootMoves(s, mind, bidRoom, moves);
  if (moves.size() == 1) { out.push_back({moves[0], 0}); return out; }
  std::vector<float> values(moves.size());
  if (s.pend == P_BID || s.pend == P_RUNOFF) {
    Move p = policyBid(s, mind, rng);
    for (size_t k = 0; k < moves.size(); k++) values[k] = -std::abs(moves[k].amt - p.amt) - 3 * moves[k].loans;
  } else {
    MoveList list; size_t done = 0; float buf[160];
    float saved = t.par[me].noise; t.par[me].noise = 0;
    while (done < moves.size()) {     // END leads each batch, so the turn-start effect is always taken out
      list.n = 0; bool lead = moves[0].type == M_END && done > 0; if (lead) list.m[list.n++] = moves[0];
      size_t from = done; while (done < moves.size() && list.n < 150) list.m[list.n++] = moves[done++];
      valueMoves(s, mind, list, buf, rng);
      for (size_t k = from; k < done; k++) values[k] = std::max(buf[k - from + lead], -1e5f);
    }
    t.par[me].noise = saved;
  }
  std::vector<int> order(moves.size()); for (size_t k = 0; k < order.size(); k++) order[k] = (int)k;
  std::stable_sort(order.begin(), order.end(), [&](int a, int b) { return values[a] > values[b]; });
  keep = std::min<int>(keep, (int)order.size());
  float top = std::min(values[order[0]], 1e4f);
  for (int k = 0; k < keep; k++) out.push_back({moves[order[k]], std::max(-40.f, std::min(0.f, values[order[k]] - top))});
  return out;
}

// 1 if the move keeps the promise, -1 if it breaks one not to do something.
inline int keeps(const State& s, const Move& m, const Term& t) {
  if (t.deed == D_BID) return s.pend == P_BID && s.deliverer == t.seat && m.type == M_BID && m.amt >= t.price;
  if (t.deed == D_YIELD && s.pend == P_BID) return -(m.type == M_BID && m.amt > 0 && s.deliverer != t.seat);      // it might be the higher one
  if (s.pend != P_ACTION) return 0;
  Term one = t; if (t.deed == D_MAKE) one.count = 1;                       // each one of several counts
  State a = s; apply(a, m); const bool done = did(one, moment(s), s.actor, m, a) == 1;
  return refrains(t.deed) ? -done : done;
}
// The best moves that keep our promises are always studied, whatever the one-ply opinion of them.
inline void addDutyArms(const State& s, Table& t, int me, const Duty* d, int nd, std::vector<Arm>& arms) {
  if (s.pend != P_ACTION || s.used >= ACTIONS) return;
  Mind mind(s, t, me); Rng rng(1);
  for (int k = 0; k < nd; k++) {
    const Term& x = d[k].t;
    if (x.who != me || !due(d, k) || x.deed == D_BID || refrains(x.deed) || (shown(x.deed) && onShow(s, x))) continue;
    MoveList list; list.add(M_END); Move opener; bool can;
    if (!dutyMoves(s, mind, x, list, &opener, &can)) { if (!can) continue; list.m[list.n++] = opener; }
    float v[160]; valueMoves(s, mind, list, v, rng);
    for (int take = 0; take < 2; take++) {
      int b = 0; for (int j = 1; j < list.n; j++) if (v[j] > -1e5f && (b == 0 || v[j] > v[b])) b = j;
      if (!b) break;
      v[b] = -1e9f; bool there = false; for (const Arm& a : arms) there |= sameMove(a.m, list.m[b]);
      if (!there) arms.push_back({list.m[b], -8.f});
    }
  }
}

// So is the best way to be quicker than the buyer in a deal of others. Whether that pays is for the playouts to say.
inline void addCrossingArms(const State& s, Table& t, int me, const Duty* d, int nd, std::vector<Arm>& arms) {
  if (s.pend != P_ACTION || s.used >= ACTIONS) return;
  Mind mind(s, t, me); Rng rng(1);
  for (int k = 0; k < nd; k++) {
    const Term& x = d[k].t;
    if (x.deed != D_BUY || !due(d, k) || partOf(d[k], me) || !reachable(x, s)) continue;
    Term mine = x; mine.who = me; mine.count = std::max(stockOf(s.p[x.seat], 0, x.colors, x.price), stockOf(s.p[x.seat], 1, x.colors, x.price)) - x.count + 1;
    MoveList list; list.add(M_END); Move opener; bool can;
    if (!dutyMoves(s, mind, mine, list, &opener, &can)) continue;
    float v[160]; valueMoves(s, mind, list, v, rng); int b = 0;
    for (int j = 1; j < list.n; j++) if (v[j] > -1e5f && (b == 0 || v[j] > v[b])) { State a = s; apply(a, list.m[j]); if (!reachable(x, a)) b = j; }
    bool there = !b; for (const Arm& a : arms) there |= sameMove(a.m, list.m[b]);
    if (!there) arms.push_back({list.m[b], -8.f});
  }
}

inline SearchResult search(const State& s, const Rivals& rivals, const Table& base, const Population& pop,
                           const SearchConfig& cfg, Rng& rng, const Duty* duties = nullptr, int nd = 0, const float* trust = nullptr, const float* react = nullptr) {
  SearchResult r; const int me = s.actor; const double start = now();
  Table t = base; rivals.cards.marginals(t.bel[me]); t.par[me] = pop.sets[0];
  for (int i = 0; i < s.n; i++) if (i != me) t.mem[i] = rivals.mem[i];   // what they have publicly lived through, never their own notes
  remember(s, t.mem[me], me);
  r.arms = screen(s, t, me, cfg.arms, cfg.bidRoom, rng);
  if (nd) addDutyArms(s, t, me, duties, nd, r.arms);
  if (nd && react) addCrossingArms(s, t, me, duties, nd, r.arms);
  const uint32_t was = react ? reach(duties, nd, s) : 0;
  std::vector<uint32_t> atOnce(r.arms.size(), 0);
  std::vector<float> bonus(r.arms.size(), 0.f);      // what a kept promise is worth to us beyond this position
  for (int k = 0; k < nd; k++) if (duties[k].t.who == me && due(duties, k) && trust[k] != 0)
    for (size_t j = 0; j < r.arms.size(); j++) { const int does = keeps(s, r.arms[j].m, duties[k].t); bonus[j] += does * trust[k]; if (does) atOnce[j] |= 1u << k; }
  auto later = [&](const Pacts& p, int j) {          // and one that is kept further on, so a move that makes it impossible costs that
    double v = 0;
    for (int k = 0; k < nd; k++) if (duties[k].t.who == me && !refrains(duties[k].t.deed) && !(atOnce[j] >> k & 1) && p.d[k].state == KEPT) v += trust[k];
    return v;
  };
  if (r.arms.size() == 1) return r;
  const int plans = std::max(1, std::min({cfg.plans, pop.count, MAX_PLANS}));
  const int keep = (int)r.arms.size();
  std::vector<int> live(keep); for (int k = 0; k < keep; k++) live[k] = k;
  int rounds = 1; while ((1 << rounds) < keep) rounds++;
  auto score = [&](int k) {           // the playout mean, pulled towards the one-ply opinion
    double centre = 0; int c = 0; for (int j : live) { centre += r.arms[j].sum; c += r.arms[j].n; }
    centre = c ? centre / c : 0;
    const Arm& a = r.arms[k];
    return (a.n * a.best() + cfg.priorWeight * (centre + cfg.priorSlope * a.prior)) / (a.n + cfg.priorWeight) - (a.m.type == M_REPRICE && bonus[k] <= 0 ? cfg.idleCost : 0) + bonus[k];
  };
  for (int round = 0; round < rounds; round++) {
    int target = cfg.sims > 0 ? std::max(1, cfg.sims / rounds / (int)live.size()) : 1 << 30;
    double stop = start + cfg.seconds * (round + 1) / rounds;
    for (int k = 0; k < target; k++) {
      uint64_t seed = rng.next(); Rng w(seed);
      const uint8_t* cards = rivals.cards.sample(w);
      State world = s; for (int i = 0; i < s.n; i++) world.p[i].card = cards[i];
      Table wt = t;
      for (int i = 0; i < s.n; i++) if (i != me) { uniformBelief(world, i, wt.bel[i]); wt.par[i] = pop.sets[rivals.style(i, w)]; }
      Pacts pacts; pacts.n = nd;
      if (nd) { Rng pw(seed ^ 0x5EED); for (int k = 0; k < nd; k++) { pacts.d[k] = duties[k]; pacts.live[k] = pw.uni() < duties[k].chance; } pacts.draw(react, s.n, me, pw); }
      for (int j : live) {
        State g = world; Table gt = wt; Rng pr(seed ^ 0xABCDEF); Arm& a = r.arms[j];
        const int plan = a.pick(plans, cfg.explore);
        gt.par[me] = pop.sets[plan]; noteLoan(gt.mem[me], s, a.m); apply(g, a.m);
        if (nd) { Pacts p = pacts; follow(p.d, nd, s.turn, moment(s), me, a.m, g); if (was) p.crossed(was, s.turn, me, g); const double v = rollout(g, gt, pr, s.turn, cfg, me, &p); a.add(plan, v + later(p, j)); }
        else a.add(plan, rollout(g, gt, pr, s.turn, cfg, me));
        r.sims++;
      }
      if (cfg.sims <= 0 && now() > stop) break;
    }
    std::vector<std::pair<double, int>> ranked; for (int j : live) ranked.push_back({-score(j), j});
    std::sort(ranked.begin(), ranked.end());
    live.resize(std::max<size_t>(1, (live.size() + 1) / 2));
    for (size_t k = 0; k < live.size(); k++) live[k] = ranked[k].second;
    if (live.size() == 1) break;
  }
  r.best = live[0];
  Move& chosen = r.arms[r.best].m;
  if (chosen.type == M_BID && !chosen.loans) chosen.amt = std::min<int>(s.p[me].cash, (int)std::lround(chosen.amt * (1 + cfg.bidBoost)));
  return r;
}

// How likely `me` is to win from here if everyone plays on in the usual way, whoever is to move. Playouts
// stop at the first turn start from turn `until` on. The same seed gives two positions the same worlds.
inline double judge(const State& s, const Rivals& rivals, const Table& base, const Population& pop, int me,
                    int until, int sims, uint64_t seed) {
  Table t = base; rivals.cards.marginals(t.bel[me]);
  for (int i = 0; i < s.n; i++) if (i != me) t.mem[i] = rivals.mem[i];
  SearchConfig cfg; cfg.marginWeight = 0; cfg.horizon = 1;
  Rng rng(seed); double sum = 0;
  for (int k = 0; k < sims; k++) {
    uint64_t own = rng.next(); Rng w(own);
    const uint8_t* cards = rivals.cards.sample(w);
    State g = s; for (int i = 0; i < s.n; i++) if (i != me) g.p[i].card = cards[i];
    Table gt = t;
    for (int i = 0; i < s.n; i++) if (i != me) { uniformBelief(g, i, gt.bel[i]); gt.par[i] = pop.sets[rivals.style(i, w)]; }
    Rng pr(own ^ 0xABCDEF); sum += rollout(g, gt, pr, until - cfg.horizon, cfg, me);
  }
  return sum / sims;
}

// What deals are worth: every seat's chance to win with each deal, in the same imagined games. Row 0 is no deal.
// A deal is two duties, the asked one first (deed < 0: none). A row holds the mean gain over no deal of each seat, its
// standard error, then how often each half was kept, and how often it would have been without a deal.
constexpr int DEAL_ROW = 2 * MAXP + 4;
inline int weighDeals(const State& s, const Rivals& rivals, const Table& base, const Population& pop, int me, const Duty* standing, int ns,
                      const Duty* given, int count, int until, int sims, double seconds, uint64_t seed, double* out, const float* react = nullptr) {
  std::vector<Duty> deals(given, given + 2 * count);
  for (int i = 0; i < count; i++) { if (deals[2 * i + 1].t.deed < 0) deals[2 * i].mate = 0; for (int h = 0; h < 2; h++) if (deals[2 * i + h].after < 0) look(deals[2 * i + h], s); }
  Table t = base; rivals.cards.marginals(t.bel[me]); const double start = now();
  for (int i = 0; i < s.n; i++) if (i != me) t.mem[i] = rivals.mem[i];
  Rng rng(seed); std::vector<double> sum((count + 1) * DEAL_ROW, 0.0); int k = 0;
  for (; k < sims && (seconds <= 0 || k < 3 || now() - start < seconds); k++) {
    uint64_t own = rng.next(); Rng w(own); const uint8_t* cards = rivals.cards.sample(w);
    State world = s; for (int i = 0; i < s.n; i++) if (i != me) world.p[i].card = cards[i];
    Table wt = t;
    for (int i = 0; i < s.n; i++) if (i != me) { uniformBelief(world, i, wt.bel[i]); wt.par[i] = pop.sets[rivals.style(i, w)]; }
    float none[MAXP] = {};
    for (int j = 0; j <= count; j++) {
      State g = world; Table gt = wt; Rng pr(own ^ 0xABCDEF); Pacts p; Rng pw(own ^ 0x5EED);
      for (int i = 0; i < ns; i++) { p.d[p.n] = standing[i]; p.live[p.n++] = pw.uni() < standing[i].chance; }
      const int first = p.n;
      if (j) for (int h = 0; h < 2; h++) { Duty d = deals[2 * (j - 1) + h]; if (d.t.deed < 0) break; if (h && d.after >= 0) d.after = first; p.d[p.n] = d; p.live[p.n++] = pw.uni() < d.chance; }
      const int last = p.n; p.draw(react, s.n, me, pw);
      std::vector<Duty> all; if (!j) all = deals;     // without a deal: who does it all the same
      while (!g.over && g.turn < s.turn + 300 && !(g.turn >= until && g.pend == P_ACTION && g.used == 0)) {
        if (j || !count) { playMove(g, gt, pr, &p); continue; }
        Move m = honestMove(g, gt, pr, p.d, p.n, p.live); const int turn = g.turn, before = moment(g), actor = g.actor;
        const uint32_t had = p.aware ? reach(p.d, p.n, g) : 0;
        apply(g, m); if (p.n) follow(p.d, p.n, turn, before, actor, m, g); if (had) p.crossed(had, turn, actor, g);
        for (int i = 0; i < count; i++) follow(&all[2 * i], all[2 * i + 1].t.deed < 0 ? 1 : 2, turn, before, actor, m, g);
      }
      if (!j) for (int i = 0; i < count; i++) for (int h = 0; h < 2; h++) sum[(i + 1) * DEAL_ROW + 2 * MAXP + 2 + h] += all[2 * i + h].state == KEPT;
      float win[MAXP] = {}, margin[MAXP];
      if (g.over) { double x[MAXP]; winShares(g, x); for (int i = 0; i < s.n; i++) win[i] = (float)x[i]; }
      else NETS[0][s.n].eval(g, win, margin);
      double* o = &sum[j * DEAL_ROW];
      if (!j) for (int i = 0; i < s.n; i++) { none[i] = win[i]; o[i] += win[i]; }
      else {
        for (int i = 0; i < s.n; i++) { double v = win[i] - none[i]; o[i] += v; o[MAXP + i] += v * v; }
        for (int h = first; h < last; h++) o[2 * MAXP + h - first] += p.d[h].state == KEPT;
      }
    }
  }
  for (int j = 0; j <= count; j++) for (int i = 0; i < DEAL_ROW; i++) {
    double m = sum[j * DEAL_ROW + i] / k;
    if (i >= MAXP && i < 2 * MAXP) { double a = out[j * DEAL_ROW + i - MAXP]; m = std::sqrt(std::max(0.0, m - a * a) / k); }
    out[j * DEAL_ROW + i] = m;
  }
  return k;
}

// Takes back other seats' sealed bids, as the Python view does, so a searcher sees only its own.
inline void withdrawSealed(State& s, int viewer) {
  if (!s.dOn) return;
  for (int i = 0; i < s.n; i++) if (i != viewer && (s.sealed >> i & 1)) {
    s.p[i].cash += s.sealedAmt[i] - LOAN * s.sealedLoans[i]; s.p[i].loans -= s.sealedLoans[i]; s.loanCards += s.sealedLoans[i];
    s.bids[i] -= s.sealedAmt[i]; s.sealedAmt[i] = s.sealedLoans[i] = 0; s.sealed &= ~(1 << i); s.wait[s.nWait++] = i;
  }
}
