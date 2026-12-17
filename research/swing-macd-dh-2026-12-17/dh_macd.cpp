#include <cstdint>
// Exact math of swing-defaults/macd.cpp (249-bar SMA-seeded EMA 12/26/9),
// additionally returning exact h and dh = h - prev for strict sign-change checks.
extern "C" void macd_dh(const double *p, int n, int8_t *state, double *out_m, double *out_s, double *out_h, double *out_dh) {
  for (int i = 248; i < n; i++) {
    const double *v = p + i - 248;
    double f = 0.0, s = 0.0, z = 0.0, h = 0.0, prev = 0.0;
    constexpr double a = 2.0 / 13.0, b = 2.0 / 27.0;
    for (int k = 0; k < 12; k++) f += v[k];
    for (int k = 0; k < 26; k++) s += v[k];
    f /= 12.0;
    s /= 26.0;
    for (int k = 12; k <= 248; k++) {
      f = v[k] * a + f * (1.0 - a);
      if (k < 25) continue;
      if (k > 25) s = v[k] * b + s * (1.0 - b);
      double m = f - s;
      if (k <= 33) {
        z += m;
        if (k == 33) z /= 9.0;
      } else {
        z = m * 0.2 + z * 0.8;
      }
      prev = h;
      h = m - z;
    }
    static constexpr int states[] = {7, 1, 8, 2, 5, 6, 4, 3};
    state[i] = states[4 * (z >= 0.0) + 2 * (h >= 0.0) + (h >= prev)];
    out_m[i] = f - s;
    out_s[i] = z;
    out_h[i] = h;
    out_dh[i] = h - prev;
  }
}
