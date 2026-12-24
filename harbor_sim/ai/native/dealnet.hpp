// A small network that guesses at once what weighDeals would find: the gain of a deal for us and for the other side, and
// how likely each half happens without a deal. Trained by lab/learn.py. A deal is described from one player's side.
#pragma once
#include "search.hpp"

constexpr int TERM_F = 40, SIDE_F = 15, DEAL_F = 2 * TERM_F + 2 * SIDE_F + 12, DEAL_OUT = 4;

inline void termFeatures(const State& s, const Mind& mind, const float* win, const Term& t, int partner, float* f) {
  if (t.deed < 0 || t.deed > D_RUSH) return;          // it has not learnt the newer ones: they are played out (ai/brain.py)
  const int d = t.who, c = std::min(firstOf(t.colors), NC - 1);     // (of several colours the caller asks for one at a time)
  const PlayerS &q = s.p[d], &o = s.p[partner];
  f[t.deed] = 1; f += 8;
  f[0] = t.price / 10.f; f[1] = t.count / 3.f; f[2] = t.side; f += 3;
  auto stored = [&](const void* g, int rows) { int k = 0; for (int i = 0; i < rows; i++) k += flat(g)[i * NC + c]; return (float)k; };
  auto low = [&](const void* g, int rows, int base) { for (int i = 0; i < rows; i++) if (flat(g)[i * NC + c]) return (float)(i + base); return 9.f; };
  if (t.deed == D_SELL || t.deed == D_MAKE || t.deed == D_BUY || t.deed == D_SHIP || t.deed == D_RUSH) {
    f[0] = stored(q.fd, FP); f[1] = stored(q.hd, HP); f[2] = q.cargo[c]; f[3] = q.fac >> c & 1;
    f[4] = stored(o.fd, FP); f[5] = stored(o.hd, HP); f[6] = o.cargo[c]; f[7] = o.fac >> c & 1;
    f[8] = s.supply[c] / 10.f; uint8_t one[NC] = {}; one[c] = 1; float best = 0;
    for (int i = 0; i < s.n; i++) if (i != d && i != partner) best = std::max(best, mind.gain(s, i, one));
    f[9] = mind.gain(s, d, one) / 10; f[10] = mind.gain(s, partner, one) / 10; f[11] = best / 10;
    f[12] = low(q.fd, FP, 1) / 5; f[13] = low(q.hd, HP, 2) / 5;
    if (t.deed == D_BUY) {
      const PlayerS& x = s.p[t.seat]; const bool factory = stored(x.fd, FP) > 0;
      const float price = factory ? low(x.fd, FP, 1) : low(x.hd, HP, 2);
      f[14] = price / 5; f[15] = price * t.count <= q.cash; f[16] = factory;
      f[17] = (factory ? hSpace(q) : shipSpace(q)) >= t.count; f[18] = price <= t.price; f[19] = q.loc == OCEAN || q.harb == t.seat;
    }
  }
  f += 20;
  if (t.deed == D_BID) {
    const PlayerS& x = s.p[t.seat]; float best = 0;
    for (int i = 0; i < s.n; i++) if (i != d && i != t.seat) best = std::max(best, std::min(mind.gain(s, i, x.cargo), mind.funds(s, i)));
    const float gain = mind.gain(s, d, x.cargo);
    f[0] = sum5(x.cargo) / 5.f; f[1] = gain / 20; f[2] = best / 20; f[3] = std::min(2.f, t.price / std::max(1.f, gain)); f[4] = (t.price - gain) / 10;
    f[5] = x.loc == OCEAN; f[6] = t.price <= mind.funds(s, d); f[7] = mind.gain(s, t.seat, x.cargo) / 20;
  }
  if (t.deed == D_SHUN) f[8] = win[std::min(firstOf(t.seat), MAXP - 1)];
}

inline void dealFeatures(const State& s, const Mind& mind, const float* win, const Duty* d, int other, float* f) {
  const int me = mind.me; memset(f, 0, DEAL_F * sizeof(float));
  const Term none = {-1}; const Term *mine = &none, *theirs = &none; int first = -1;
  for (int h = 0; h < 2; h++) if (d[h].t.deed >= 0) { (d[h].t.who == me ? mine : theirs) = &d[h].t; if (first < 0) first = d[h].t.who; }
  termFeatures(s, mind, win, *mine, other, f); termFeatures(s, mind, win, *theirs, me, f + TERM_F); f += 2 * TERM_F;
  for (int seat : {me, other}) {
    const PlayerS& q = s.p[seat];
    f[0] = q.cash / 20.f; f[1] = q.loans / 2.f; f[2] = q.nfac / 4.f; f[3] = q.wh / 5.f; f[4] = fSpace(q) / 4.f; f[5] = hSpace(q) / 3.f; f[6 + q.loc] = 1;
    f[10] = sum5(q.cargo) / 5.f; f[11] = fStored(q) / 5.f; f[12] = hStored(q) / 4.f; f[13] = mind.islandNow(s, seat) / 50; f[14] = sum5(q.hold) / 4.f; f += SIDE_F;
  }
  float top = 0; for (int i = 0; i < s.n; i++) if (i != me && i != other) top = std::max(top, win[i]);
  f[0] = s.n == 3; f[1] = s.n == 4; f[2] = s.n == 5; f[3] = mind.left; f[4] = win[me]; f[5] = win[other]; f[6] = top;
  f[7] = first == me; f[8] = d[1].t.deed >= 0 && d[1].t.trade; f[9] = (me - s.cur + s.n) % s.n / 4.f; f[10] = (other - s.cur + s.n) % s.n / 4.f; f[11] = s.pend == P_BID;
}

struct DealNet {
  int h1 = 0, h2 = 0; std::vector<float> w1, b1, w2, b2, w3, b3;
  void eval(const float* x, float* out) const {
    static thread_local std::vector<float> a, b; a.assign(b1.begin(), b1.end()); b.assign(b2.begin(), b2.end());
    for (int i = 0; i < DEAL_F; i++) if (x[i] != 0) { const float v = x[i], *w = &w1[(size_t)i * h1]; for (int j = 0; j < h1; j++) a[j] += v * w[j]; }
    for (int i = 0; i < h1; i++) if (a[i] > 0) { const float v = a[i], *w = &w2[(size_t)i * h2]; for (int j = 0; j < h2; j++) b[j] += v * w[j]; }
    for (int k = 0; k < DEAL_OUT; k++) out[k] = b3[k];
    for (int i = 0; i < h2; i++) if (b[i] > 0) for (int k = 0; k < DEAL_OUT; k++) out[k] += b[i] * w3[(size_t)i * DEAL_OUT + k];
  }
};
extern DealNet DEALS;

// Before the cut a position is judged by the value network, at a turn start like those it was trained on.
inline void chances(const State& s, float* win) { float margin[MAXP]; if (NETS[0][s.n].ready()) NETS[0][s.n].eval(s, win, margin); else for (int i = 0; i < s.n; i++) win[i] = 1.f / s.n; }
