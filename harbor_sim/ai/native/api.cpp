// The C interface used by ai/bridge.py.
#include "engine.hpp"
#define API extern "C" __declspec(dllexport)
uint8_t CARDS[5][NC];
#include "net.hpp"
Net NETS[2][MAXP + 1];
int16_t ISL[5][ISL_SIZE], ISL_ALL[ISL_SIZE];
API int house_state_size() { return sizeof(State); }
API int house_move_size() { return sizeof(Move); }
API void house_init(const uint8_t* cards) { memcpy(CARDS, cards, sizeof CARDS); fillIslandTables(); }
API void house_apply(State* s, const Move* m) { apply(*s, *m); }
API void house_scores(const State* s, int* out) { for (int i = 0; i < s->n; i++) { FinalScore f = finalScore(*s, i); out[2 * i] = f.total; out[2 * i + 1] = f.fac; } }

#include "policy.hpp"
// One policy decision for the acting seat, with uniform beliefs. params: n * NPARAMS floats.
API int house_nparams() { return NPARAMS; }
API void house_policy_move(const State* s, const float* params, uint64_t seed, Move* out) {
  Table t; memcpy(t.par, params, sizeof(Params) * s->n);
  for (int i = 0; i < s->n; i++) uniformBelief(*s, i, t.bel[i]);
  Rng rng(seed); *out = policyMove(*s, t, rng);
}
// Plays `games` starting states to the end. out[g]: win share per seat (5), margin per seat (5), turns, decisions.
API void house_play(const State* starts, int games, const float* params, uint64_t seed, int maxTurn, double* out) {
  for (int g = 0; g < games; g++) {
    State s = starts[g]; Table t; memcpy(t.par, params + (size_t)g * MAXP * NPARAMS, sizeof t.par);
    for (int i = 0; i < s.n; i++) uniformBelief(s, i, t.bel[i]);
    Rng rng(seed + g * 7919ull); double* o = out + 12 * g; for (int i = 0; i < 12; i++) o[i] = 0;
    o[11] = playOut(s, t, rng, maxTurn); o[10] = s.turn;
    if (!s.over) { o[10] = -s.turn; continue; }
    winShares(s, o);
    for (int i = 0; i < s.n; i++) { int best = -100000; for (int j = 0; j < s.n; j++) if (j != i) best = std::max(best, finalScore(s, j).total); o[5 + i] = finalScore(s, i).total - best; }
  }
}

#include "search.hpp"
constexpr int CONFIG = 17;             // numbers in a search configuration
static SearchConfig readConfig(const double* c) {
  SearchConfig cfg; cfg.seconds = c[0]; cfg.sims = (int)c[1]; cfg.arms = (int)c[2]; cfg.maxExtraTurns = (int)c[3];
  cfg.marginWeight = (float)c[4]; cfg.priorWeight = (float)c[5]; cfg.priorSlope = (float)c[6]; cfg.horizon = (int)c[7]; cfg.net = (int)c[8]; cfg.plans = (int)c[9]; cfg.explore = (float)c[10]; cfg.idleCost = (float)c[11]; cfg.bidRoom = (int)c[12]; cfg.bidBoost = (float)c[13]; return cfg;
}
// For studying what moves give away: house_match writes every move (bids once revealed) with the state it was made in.
static State* traceState = nullptr; static Move* traceMove = nullptr; static int* traceSeat = nullptr; static int traceRoom = 0, traceCount = 0;
API void house_trace(State* s, Move* m, int* seat, int room) { traceState = s; traceMove = m; traceSeat = seat; traceRoom = room; traceCount = 0; }
API int house_trace_count() { return traceCount; }
static void trace(const State& s, int seat, const Move& m) { if (traceCount < traceRoom) { traceState[traceCount] = s; traceMove[traceCount] = m; traceSeat[traceCount++] = seat; } }

// One game with some seats searching. Searchers get beliefs from revealed bids only and never see sealed
// bids or cards. out: win share (5), margin (5), turns, decisions, search seconds, searches,
// mean belief in the true cards at the end.
API void house_match(const State* startState, const float* params, const int* searching, const double* cfgs, const float* popSets,
                     int popCount, uint64_t seed, int maxTurn, double* out) {
  State s = *startState; Table t; memcpy(t.par, params, sizeof t.par);
  for (int i = 0; i < s.n; i++) uniformBelief(s, i, t.bel[i]);
  Rivals rivals[MAXP]; Population mine[MAXP]; RivalConfig learn[MAXP];
  for (int i = 0; i < s.n; i++) {     // the last three numbers: this searcher's part of the population, and how it learns
    const double* c = cfgs + i * CONFIG; const Params* sets = reinterpret_cast<const Params*>(popSets);
    mine[i] = c[15] > 0 ? Population{sets + (int)c[14], (int)c[15]} : Population{sets, popCount};
    if ((int)c[16] & 16) learn[i] = RivalConfig::plain();
    learn[i].styles = (int)c[16] & 1; learn[i].cardsFromMoves = (int)c[16] & 2;
    rivals[i].init(s, i, mine[i].count);
    if ((int)c[16] & 4) for (int d = 0; d < rivals[i].cards.deals; d++) {   // a study: told the true cards
      bool right = true; for (int j = 0; j < s.n; j++) right &= rivals[i].cards.card[d][j] == s.p[j].card;
      rivals[i].cards.w[d] = right;
    }
    learn[i].cards = !((int)c[16] & 12);                                 // 8: never learns them
  }
  Rng rng(seed); int decisions = 0; double spent = 0; int searches = 0;
  State auction; bool inAuction = false, inRunoff = false;
  while (!s.over && s.turn <= maxTurn) {
    int a = s.actor; Move m;
    if (s.pend == P_BID && !inAuction) { auction = s; inAuction = true; }
    if (s.pend == P_RUNOFF && !inRunoff) { auction = s; inRunoff = true; }
    if (searching[a]) {
      SearchConfig cfg = readConfig(cfgs + a * CONFIG);
      State view = s; withdrawSealed(view, a);
      for (int i = 0; i < s.n; i++) if (i != a) view.p[i].card = 0;
      remember(s, t.mem[a], a);
      double t0 = now(); SearchResult r = search(view, rivals[a], t, mine[a], cfg, rng); spent += now() - t0; searches++;
      m = r.arms[r.best].m;
      if (m.type == M_LOAN || m.type == M_REPAY) { t.mem[a].loanTurn = s.turn; t.mem[a].loanMove = m.type; }
    } else m = policyMove(s, t, rng);
    if (m.type != M_BID) trace(s, a, m);
    if (m.type != M_BID) for (int v = 0; v < s.n; v++) if (searching[v]) rivals[v].observe(s, a, m, mine[v], learn[v]);
    apply(s, m); decisions++;
    if (inRunoff && s.pend != P_RUNOFF) {
      for (int k = 0; k < auction.nWait; k++) {
        Move bid; memset(&bid, 0, sizeof bid); bid.type = M_BID; bid.amt = s.bids[auction.wait[k]] - auction.bids[auction.wait[k]];
        trace(auction, auction.wait[k], bid);
      }
      inRunoff = false;
    }
    if (inAuction && s.pend != P_BID) {     // the first round has just been revealed
      for (int i = 0; i < s.n; i++) if (i != auction.deliverer) {
        Move bid; memset(&bid, 0, sizeof bid); bid.type = M_BID; bid.amt = s.bids[i];
        trace(auction, i, bid);
        for (int v = 0; v < s.n; v++) if (searching[v]) rivals[v].observe(auction, i, bid, mine[v], learn[v]);
      }
      inAuction = false;
    }
  }
  for (int i = 0; i < 15; i++) out[i] = 0;
  out[10] = s.over ? s.turn : -s.turn; out[11] = decisions; out[12] = spent; out[13] = searches;
  double truth = 0; int k = 0;
  for (int v = 0; v < s.n; v++) if (searching[v]) { Belief b; rivals[v].cards.marginals(b); for (int i = 0; i < s.n; i++) if (i != v) { truth += b[i][s.p[i].card]; k++; } }
  out[14] = k ? truth / k : 0;
  if (!s.over) return;
  winShares(s, out);
  for (int i = 0; i < s.n; i++) { int best = -100000; for (int j = 0; j < s.n; j++) if (j != i) best = std::max(best, finalScore(s, j).total); out[5 + i] = finalScore(s, i).total - best; }
}

// The live bot (ai/bot.py).
API int house_rivals_size() { return sizeof(Rivals); }
API int house_memory_size() { return sizeof(Memory); }
API void house_memory_init(Memory* m) { *m = Memory(); }
API void house_rivals_init(const State* s, int seat, int styles, Rivals* r) { r->init(*s, seat, styles); }
API void house_rivals_observe(const State* s, int seat, const Move* m, const float* popSets, int popCount, Rivals* r) {
  r->observe(*s, seat, *m, Population{reinterpret_cast<const Params*>(popSets), popCount}, RivalConfig());
}
// What one move says before any weighing: fit[style][card] and, for a bid, generic[card]. Returns its kind, -1 for nothing.
API int house_rivals_evidence(const State* s, int seat, const Move* m, const float* popSets, int popCount, float temperature, int first, Rivals* r, float* fit, double* generic) {
  if (seat == r->cards.me) return -1;
  if (first) r->live(*s, seat, *m);
  Evidence e = r->evidence(*s, seat, *m, Population{reinterpret_cast<const Params*>(popSets), popCount}, temperature);
  memcpy(fit, e.fit, sizeof e.fit); memcpy(generic, e.generic, sizeof e.generic); return e.kind;
}
// cards: 5 x 5, seat by card, styles: 5 x MAX_STYLES, seat by style.
API void house_rivals_read(const Rivals* r, float* cards, float* styles) {
  Belief m; r->cards.marginals(m); memcpy(cards, m, sizeof m); if (styles) memcpy(styles, r->weight, sizeof r->weight);
}
// report: playouts, estimated win probability of the chosen move, candidates. top: the moves studied most,
// with (estimate, playouts) each, unused rows have 0 playouts.
API void house_search(const State* s, const Rivals* b, Memory* memory, const float* popSets, int popCount, const double* config,
                      uint64_t seed, Move* out, double* report, int nTop, Move* top, double* topStats,
                      const Duty* duties, int nd, const float* trust, const float* react) {
  Table t; Population pop{reinterpret_cast<const Params*>(popSets), popCount};
  for (int i = 0; i < s->n; i++) { t.par[i] = pop.sets[0]; uniformBelief(*s, i, t.bel[i]); }
  int me = s->actor; remember(*s, *memory, me); t.mem[me] = *memory;
  Rng rng(seed); SearchResult r = search(*s, *b, t, pop, readConfig(config), rng, duties, nd, trust, react);
  *out = r.arms[r.best].m;
  if (out->type == M_LOAN || out->type == M_REPAY) { memory->loanTurn = s->turn; memory->loanMove = out->type; }
  std::vector<const Arm*> order; for (const Arm& a : r.arms) order.push_back(&a);
  std::stable_sort(order.begin(), order.end(), [&](const Arm* a, const Arm* b) { return a == &r.arms[r.best] || (b != &r.arms[r.best] && a->n > b->n); });
  for (int k = 0; k < nTop; k++) { topStats[2 * k] = topStats[2 * k + 1] = 0; if (k < (int)order.size()) { top[k] = order[k]->m; topStats[2 * k] = order[k]->best(); topStats[2 * k + 1] = order[k]->n; } }
  report[0] = r.sims; report[1] = r.arms[r.best].best(); report[2] = (double)r.arms.size();
}

// The chance of winning that a position gives `me` (ai/judge.py).
API double house_judge(const State* s, const Rivals* b, const Memory* memory, const float* popSets, int popCount, int me, int until, int sims, uint64_t seed) {
  Table t; Population pop{reinterpret_cast<const Params*>(popSets), popCount};
  for (int i = 0; i < s->n; i++) { t.par[i] = pop.sets[0]; uniformBelief(*s, i, t.bel[i]); }
  t.mem[me] = *memory; return judge(*s, *b, t, pop, me, until, sims, seed);
}

// The value network.
API int house_feature_count(int n) { return featureCount(n); }
API void house_features(const State* s, float* x) { features(*s, x); }
API void house_net_set(int slot, int n, int h1, int h2, const float* w) {   // w1 (in x h1), b1, w2 (h1 x h2), b2, w3 (h2 x out), b3
  Net& net = NETS[slot][n]; net.in = featureCount(n); net.h1 = h1; net.h2 = h2; net.out = 2 * n;
  auto take = [&](std::vector<float>& v, size_t k) { v.assign(w, w + k); w += k; };
  take(net.w1, (size_t)net.in * h1); take(net.b1, h1); take(net.w2, (size_t)h1 * h2); take(net.b2, h2); take(net.w3, (size_t)h2 * net.out); take(net.b3, net.out);
}
API void house_net_eval(const State* s, float* win, float* margin) { NETS[0][s->n].eval(*s, win, margin); }

// Plays each start to the end and keeps `keep` random turn starts of each game. Labels are in turn order
// from the player to move: win shares (n), then margins / 30 clipped to +-2 (n). Returns the rows written.
// With sims > 0 every seat searches with `config`, so the data shows strong play.
API int house_generate(const State* starts, int games, const float* params, const double* config, uint64_t seed, int keep, int maxTurn, float* X, float* Y) {
  int rows = 0; SearchConfig cfg = readConfig(config); std::vector<State> seen;
  for (int g = 0; g < games; g++) {
    State s = starts[g]; Table t; memcpy(t.par, params + (size_t)g * MAXP * NPARAMS, sizeof t.par);
    for (int i = 0; i < s.n; i++) uniformBelief(s, i, t.bel[i]);
    Rng rng(seed + g * 1000003ull); seen.clear(); const int n = s.n;
    Rivals rivals[MAXP]; if (cfg.sims > 0) for (int i = 0; i < n; i++) rivals[i].init(s, i, n);
    Population pop{reinterpret_cast<const Params*>(params + (size_t)g * MAXP * NPARAMS), n};
    while (!s.over && s.turn <= maxTurn) {
      if (s.pend == P_ACTION && s.used == 0 && (seen.empty() || seen.back().turn != s.turn)) seen.push_back(s);
      Move m;
      if (cfg.sims > 0 && rng.uni() < 0.9) {
        State v = s; withdrawSealed(v, s.actor); remember(s, t.mem[s.actor], s.actor);
        SearchResult r = search(v, rivals[s.actor], t, pop, cfg, rng); m = r.arms[r.best].m;
        if (m.type == M_LOAN || m.type == M_REPAY) { t.mem[s.actor].loanTurn = s.turn; t.mem[s.actor].loanMove = m.type; }
      } else m = policyMove(s, t, rng);
      apply(s, m);
    }
    if (!s.over) continue;
    double w[MAXP]; winShares(s, w); float mg[MAXP];
    for (int i = 0; i < n; i++) { int b = -100000; for (int j = 0; j < n; j++) if (j != i) b = std::max(b, finalScore(s, j).total); mg[i] = std::max(-2.f, std::min(2.f, (finalScore(s, i).total - b) / 30.f)); }
    for (int k = 0; k < keep && !seen.empty(); k++) {
      int q = rng.below((int)seen.size()); const State& p = seen[q];
      features(p, X + (size_t)rows * featureCount(n)); float* y = Y + (size_t)rows * 2 * n;
      for (int j = 0; j < n; j++) { int i = (p.cur + j) % n; y[j] = (float)w[i]; y[n + j] = mg[i]; }
      rows++; seen[q] = seen.back(); seen.pop_back();
    }
  }
  return rows;
}

#include "dealnet.hpp"
DealNet DEALS;
API int house_deal_features() { return DEAL_F; }
static void describe(const State& s, const Rivals& b, int me, const Duty* deals, const int* others, int count, float* x, float* out) {
  Table t; t.par[me] = Params(); t.par[me].horizon = .3f; t.mem[me] = Memory(); b.cards.marginals(t.bel[me]); Mind mind(s, t, me);
  float win[MAXP] = {}, row[DEAL_F]; chances(s, win);
  for (int k = 0; k < count; k++) { float* f = x ? x + (size_t)k * DEAL_F : row; dealFeatures(s, mind, win, deals + 2 * k, others[k], f); if (out) DEALS.eval(f, out + (size_t)k * DEAL_OUT); }
}
API void house_deal_describe(const State* s, const Rivals* b, int me, const Duty* deals, const int* others, int count, float* x) { describe(*s, *b, me, deals, others, count, x, nullptr); }
API void house_deal_guess(const State* s, const Rivals* b, int me, const Duty* deals, const int* others, int count, float* out) { describe(*s, *b, me, deals, others, count, nullptr, out); }
API void house_deal_net(int h1, int h2, const float* w) {
  DEALS.h1 = h1; DEALS.h2 = h2; auto take = [&](std::vector<float>& v, size_t k) { v.assign(w, w + k); w += k; };
  take(DEALS.w1, (size_t)DEAL_F * h1); take(DEALS.b1, h1); take(DEALS.w2, (size_t)h1 * h2); take(DEALS.b2, h2); take(DEALS.w3, (size_t)h2 * DEAL_OUT); take(DEALS.b3, DEAL_OUT);
}
// Talk (talk.hpp).
API int house_duty_size() { return sizeof(Duty); }
API int house_possible(const State* s, const Term* t) { return possible(*t, *s); }
// Notes what can be done right away of each duty that is due, when a deal is made.
API void house_begin(Duty* d, int nd, const State* s) { for (int k = 0; k < nd; k++) if (d[k].after < 0) look(d[k], *s); }
API int house_moment(const State* s) { return moment(*s); }
API void house_follow(Duty* d, int nd, int turn, int before, int actor, const Move* m, const State* after) { follow(d, nd, turn, before, actor, *m, *after); }
// Which duties are due and can still be done as far as the goods go, as a mask. And from whom a move buys, -1 for nobody.
API int house_reach(const Duty* d, int nd, const State* s) { return (int)reach(d, nd, *s); }
API int house_bought_from(const Move* m, const State* after, int who) { int n[NC] = {}; const int seller = boughtFrom(*m, *after, who, n); return n[0] + n[1] + n[2] + n[3] + n[4] > 0 ? seller : -1; }
API int house_keeps(const State* s, const Move* m, const Term* t) { return keeps(*s, *m, *t); }
API int house_deals(const State* s, const Rivals* b, const Memory* memory, const float* popSets, int popCount, int me, const Duty* standing, int ns,
                    const Duty* deals, int count, int until, int sims, double seconds, uint64_t seed, double* out, const float* react) {
  Table t; Population pop{reinterpret_cast<const Params*>(popSets), popCount};
  for (int i = 0; i < s->n; i++) { t.par[i] = pop.sets[0]; uniformBelief(*s, i, t.bel[i]); }
  t.mem[me] = *memory; return weighDeals(*s, *b, t, pop, me, standing, ns, deals, count, until, sims, seconds, seed, out, react);
}
// What a claim about a card tells: like[card] is how likely they would say it with that card.
API void house_rivals_hint(Rivals* r, int seat, const double* like) { r->cards.update(seat, like); }
API void house_withdraw(State* s, int viewer) { withdrawSealed(*s, viewer); }
