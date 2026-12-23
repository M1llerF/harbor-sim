// The learned value: from a complete position at the start of a turn to every seat's chance of winning and
// expected margin. Seats are encoded in turn order from the player to move. ai/train.py makes the weights.
#pragma once
#include "engine.hpp"
#include <cmath>
#include <vector>

constexpr int SEAT_F = 58, GLOBAL_F = 24;
inline int featureCount(int n) { return n * SEAT_F + GLOBAL_F; }

inline void features(const State& s, float* x) {
  const int n = s.n; memset(x, 0, sizeof(float) * featureCount(n));
  int order[NC] = {0, 1, 2, 3, 4};      // colours from the scarcest
  std::sort(order, order + NC, [&](int a, int b) { return s.supply[a] != s.supply[b] ? s.supply[a] < s.supply[b] : a < b; });
  int score[MAXP], best = -100000, second = -100000;
  for (int i = 0; i < n; i++) { score[i] = finalScore(s, i).total; if (score[i] > best) { second = best; best = score[i]; } else if (score[i] > second) second = score[i]; }
  int isl[MAXP]; for (int i = 0; i < n; i++) isl[i] = islandValue(s.p[i].card, s.p[i].island);
  auto gain = [&](int i, const uint8_t* bag) { uint8_t t[NC]; for (int c = 0; c < NC; c++) t[c] = s.p[i].island[c] + bag[c]; return islandValue(s.p[i].card, t) - isl[i]; };
  float* f = x;
  for (int k = 0; k < n; k++, f += SEAT_F) {
    const int i = (s.cur + k) % n; const PlayerS& p = s.p[i]; const uint8_t* card = CARDS[p.card]; int j = 0;
    f[j++] = p.cash / 20.f; f[j++] = std::min<int>(p.cash, 6) / 6.f; f[j++] = p.loans; f[j++] = isl[i] / 40.f;
    f[j++] = score[i] / 50.f; f[j++] = (score[i] - (score[i] == best ? second : best)) / 30.f; f[j++] = fStored(p) / 4.f;
    int kinds = 0, most = 0; for (int c = 0; c < NC; c++) { kinds += p.island[c] > 0; most = std::max<int>(most, p.island[c]); }
    f[j++] = kinds == 5; f[j++] = kinds / 5.f; f[j++] = most / 4.f;
    for (int r = 0; r < NC; r++) f[j++] = p.island[card[r]] / 4.f;
    for (int r = 0; r < NC; r++) f[j++] = p.cargo[card[r]] / 2.f;
    for (int r = 0; r < NC; r++) f[j++] = p.hold[card[r]] / 2.f;
    for (int r = 0; r < NC; r++) f[j++] = p.fac >> order[r] & 1;
    int load = sum5(p.cargo); f[j++] = load / 5.f; f[j++] = load == 5;
    if (load) {
      int top = 0; for (int o = 0; o < n; o++) if (o != i) top = std::max(top, std::min<int>(gain(o, p.cargo), s.p[o].cash + 10));
      f[j] = gain(i, p.cargo) / 20.f; f[j + 1] = top / 20.f;
    }
    j += 2;
    f[j++] = p.loc == OCEAN; f[j++] = p.loc == HARBOR; f[j++] = p.loc == BANK; f[j++] = p.nfac / 4.f; f[j++] = p.wh / 5.f;
    f[j++] = fSpace(p) / 4.f; f[j++] = hSpace(p) / 4.f; f[j++] = hStored(p) / 4.f;
    for (int r = 0; r < FP; r++) f[j++] = sum5(p.fd[r]) / 3.f;
    for (int r = 0; r < HP; r++) f[j++] = sum5(p.hd[r]) / 3.f;
    f[j++] = s.aOn[0] && s.aWho[0] == i; f[j++] = s.aOn[1] && s.aWho[1] == i;
    int hk = 0, fk = 0; for (int c = 0; c < NC; c++) { int h = 0, g = 0; for (int r = 0; r < HP; r++) h += p.hd[r][c]; for (int r = 0; r < FP; r++) g += p.fd[r][c]; hk += h > 0; fk += g > 0; }
    f[j++] = hk / 3.f; f[j++] = fk / 3.f;
    int low = p.fac && ((p.fac >> order[0] & 1) + (p.fac >> order[1] & 1)); f[j++] = low;
  }
  int j = 0;
  for (int r = 0; r < NC; r++) f[j++] = s.supply[order[r]] / (float)s.total;
  int two = s.supply[order[0]] + s.supply[order[1]];
  f[j++] = two / (2.f * s.total); f[j++] = two <= 2; f[j++] = two <= 5; f[j++] = s.turn / 150.f; f[j++] = s.loanCards / 10.f;
  for (int l = 0; l < LOTS; l++) f[j++] = sum5(s.conLot[l]) / 4.f;
  for (int l = 0; l < LOTS; l++) f[j++] = s.cashLot[l] / 10.f;
  f[j++] = s.tokens; f[j++] = s.aOn[0]; f[j++] = s.aOn[1]; f[j++] = s.aCash / 10.f; f[j++] = auctionSize(s, 1) / 4.f;
  f[j++] = s.aOn[0] ? sum5(s.conLot[s.aLot[0]]) / 4.f : 0; f[j++] = s.aOn[1] ? s.cashLot[s.aLot[1]] / 10.f : 0; f[j++] = 1;
}

struct Net {                            // two hidden layers (ReLU), out: n win logits, then n margins / 30
  int in = 0, h1 = 0, h2 = 0, out = 0;
  std::vector<float> w1, b1, w2, b2, w3, b3;
  bool ready() const { return in > 0; }
  static void layer(const float* x, int n, const std::vector<float>& w, const std::vector<float>& b, int m, float* y) {
    memcpy(y, b.data(), m * sizeof(float));
    for (int i = 0; i < n; i++) if (x[i] != 0) { const float v = x[i], *r = &w[(size_t)i * m]; for (int k = 0; k < m; k++) y[k] += v * r[k]; }
  }
  void eval(const State& s, float* win, float* margin) const {   // by seat number
    alignas(16) float x[MAXP * SEAT_F + GLOBAL_F], a[256], b[256], y[2 * MAXP];
    features(s, x);
    layer(x, in, w1, b1, h1, a); for (int k = 0; k < h1; k++) a[k] = a[k] > 0 ? a[k] : 0;
    layer(a, h1, w2, b2, h2, b); for (int k = 0; k < h2; k++) b[k] = b[k] > 0 ? b[k] : 0;
    layer(b, h2, w3, b3, out, y);
    float top = y[0], z = 0; for (int k = 1; k < s.n; k++) top = std::max(top, y[k]);
    for (int k = 0; k < s.n; k++) z += y[k] = std::exp(y[k] - top);
    for (int k = 0; k < s.n; k++) { int i = (s.cur + k) % s.n; win[i] = y[k] / z; margin[i] = 30 * y[s.n + k]; }
  }
};
extern Net NETS[2][MAXP + 1];           // by slot and player count, the second slot lets two networks duel
