// Small CPU-only sequence models for the memory-limited paper worker.
// Row-major dense layers with a bias at the end of each row.
#include <algorithm>
#include <cmath>
#include <random>

namespace {
constexpr int T = 32, F = 47, H = 8, K = 5, Layers = 5;
static_assert(T == (1 << Layers));
constexpr int Gate = H * (F + H + 1), Head = K * (H + 1);
constexpr int Gru = 3 * Gate;
constexpr int First = H * (2 * F + 1), Hidden = H * (2 * H + 1);
constexpr int Tcn = First + (Layers - 1) * Hidden;
constexpr int Max = std::max(Gru, Tcn) + Head;

void dense(const double* w, const double* x, int width, double* y, int rows) {
    for (int j = 0; j < rows; ++j, w += width + 1) {
        double v = w[width];
        for (int i = 0; i < width; ++i) v += w[i] * x[i];
        y[j] = v;
    }
}

// Accumulate gradients for a shared layer and its input.
void backward(const double* w, const double* x, int width, const double* dy,
              int rows, double* dw, double* dx) {
    for (int j = 0; j < rows; ++j, w += width + 1, dw += width + 1) {
        for (int i = 0; i < width; ++i) {
            dw[i] += dy[j] * x[i];
            if (dx) dx[i] += dy[j] * w[i];
        }
        dw[width] += dy[j];
    }
}

void heads(const double* w, const double* hidden, double* out, int index,
           double* grad, double* dh) {
    dense(w, hidden, H, out, K);
    if (index >= 0) {
        double dy[K]{};
        dy[index] = 1;
        backward(w, hidden, H, dy, K, grad, dh);
    }
}

void gru(const double* w, const double* input, double* out, int index, double* grad,
         double* encoding, const double* upstream) {
    constexpr int N = F + H;
    struct Cell {
        double x[N], reset_x[N], z[H], r[H], n[H];
    } cells[T];
    double state[H]{};
    for (auto& c : cells) {
        std::copy_n(input, F, c.x);
        input += F;
        std::copy_n(state, H, c.x + F);
        dense(w, c.x, N, c.z, H);
        dense(w + Gate, c.x, N, c.r, H);
        std::copy_n(c.x, F, c.reset_x);
        for (int j = 0; j < H; ++j) {
            c.z[j] = 1 / (1 + std::exp(-c.z[j]));
            c.r[j] = 1 / (1 + std::exp(-c.r[j]));
            c.reset_x[F+j] = c.r[j] * state[j];
        }
        dense(w + 2*Gate, c.reset_x, N, c.n, H);
        for (int j = 0; j < H; ++j) {
            c.n[j] = std::tanh(c.n[j]);
            state[j] += c.z[j] * (c.n[j] - state[j]);
        }
    }
    double dh[H]{};
    if (encoding) {
        std::copy_n(state, H, encoding);
        return;
    }
    if (upstream) {
        std::copy_n(upstream, H, dh);
    } else {
        heads(w + Gru, state, out, index, grad ? grad + Gru : nullptr, dh);
        if (index < 0) return;
    }

    for (int t = T - 1; t >= 0; --t) {
        const Cell& c = cells[t];
        double dz[H], dr[H], dn[H], dx[N]{}, dreset[N]{};
        for (int j = 0; j < H; ++j) {
            dz[j] = dh[j] * (c.n[j] - c.x[F+j]) * c.z[j] * (1 - c.z[j]);
            dn[j] = dh[j] * c.z[j] * (1 - c.n[j] * c.n[j]);
        }
        backward(w + 2*Gate, c.reset_x, N, dn, H, grad + 2*Gate, dreset);
        for (int j = 0; j < H; ++j) {
            dr[j] = dreset[F+j] * c.x[F+j] * c.r[j] * (1 - c.r[j]);
            dx[F+j] = dh[j] * (1 - c.z[j]) + dreset[F+j] * c.r[j];
        }
        backward(w, c.x, N, dz, H, grad, dx);
        backward(w + Gate, c.x, N, dr, H, grad + Gate, dx);
        std::copy_n(dx + F, H, dh);
    }
}

// Kernel size 2, causal dilations 1,2,4,8,16. Compute only ancestors
// of the final time point. At layer l, adjacent inputs represent positions
// 2^l apart in the original sequence. Each layer shares a single filter bank.
void tcn(const double* w, const double* input, double* out, int index, double* grad,
         double* encoding, const double* upstream) {
    double y[Layers][T/2*H], dy[Layers][T/2*H]{};
    for (int l = 0; l < Layers; ++l) {
        const int width = 2 * (l ? H : F);
        const int offset = l ? First + (l-1)*Hidden : 0;
        const double* x = l ? y[l-1] : input;
        for (int t = 0; t < (T >> (l+1)); ++t) {
            double* v = y[l] + t*H;
            dense(w + offset, x + t*width, width, v, H);
            for (int j = 0; j < H; ++j) v[j] = std::tanh(v[j]);
        }
    }
    if (encoding) {
        std::copy_n(y[Layers-1], H, encoding);
        return;
    }
    if (upstream) {
        std::copy_n(upstream, H, dy[Layers-1]);
    } else {
        heads(w + Tcn, y[Layers-1], out, index, grad ? grad + Tcn : nullptr, dy[Layers-1]);
        if (index < 0) return;
    }
    for (int l = Layers - 1; l >= 0; --l) {
        const int width = 2 * (l ? H : F);
        const int offset = l ? First + (l-1)*Hidden : 0;
        const double* x = l ? y[l-1] : input;
        for (int t = 0; t < (T >> (l+1)); ++t) {
            const double* v = y[l] + t*H;
            double* d = dy[l] + t*H;
            for (int j = 0; j < H; ++j) d[j] *= 1 - v[j]*v[j];
            backward(w + offset, x + t*width, width, d, H, grad + offset,
                     l ? dy[l-1] + t*width : nullptr);
        }
    }
}
} // namespace

extern "C" int parameters(int kind, int steps, int features, int heads) {
    if (steps != T || features != F || heads != K) return 0;
    return (kind ? Tcn : Gru) + Head;
}

extern "C" void initialize(int kind, double* w) {
    std::mt19937 rng(701 + kind);
    auto layer = [&](int width, int rows, double gain) {
        std::uniform_real_distribution<double> draw(-1, 1);
        const double scale = gain * std::sqrt(6.0 / (width + rows));
        for (int r = 0; r < rows; ++r) {
            for (int i = 0; i < width; ++i) *w++ = scale * draw(rng);
            *w++ = 0;
        }
    };
    if (kind) {
        layer(2*F, H, 1);
        for (int l = 1; l < Layers; ++l) layer(2*H, H, 1);
    } else {
        for (int l = 0; l < 3; ++l) layer(F+H, H, 1);
    }
    layer(H, K, .15);
}

// index=-1 for inference. Otherwise return d(output[index])/d(weights).
extern "C" void forward(int kind, const double* w, const double* x, double* out,
                        int index, double* grad) {
    if (index < -1 || index >= K) return;
    if (index >= 0) std::fill_n(grad, (kind ? Tcn : Gru) + Head, 0.);
    (kind ? tcn : gru)(w, x, out, index, grad, nullptr, nullptr);
}

// Reuse the frozen pretrained representation for the five new readouts.
extern "C" int representation(int kind, const double* w, const double* x, double* out, int width) {
    if (width != H) return 0;
    (kind ? tcn : gru)(w, x, nullptr, -1, nullptr, out, nullptr);
    return H;
}

// Backpropagate a loss on the last hidden state, bypassing the legacy heads.
extern "C" int encoder_gradient(int kind, const double* w, const double* x,
                                const double* upstream, int width, double* grad) {
    if (width != H || (kind != 0 && kind != 1)) return 0;
    const int size = kind ? Tcn : Gru;
    std::fill_n(grad, size, 0.);
    (kind ? tcn : gru)(w, x, nullptr, -1, grad, nullptr, upstream);
    return size;
}

// Keep a bounded step and report displacement from the shared starting point.
extern "C" double encoder_step(int kind, double* w, const double* x,
                               const double* upstream, int width, double rate,
                               const double* initial, double* distance) {
    double grad[Max];
    const int n = encoder_gradient(kind, w, x, upstream, width, grad);
    if (!n || !std::isfinite(rate) || rate <= 0) return -1;
    double squared = 0.;
    for (int i = 0; i < n; ++i) squared += grad[i] * grad[i];
    if (!std::isfinite(squared)) return -1;
    const double norm = std::sqrt(squared);
    const double step = rate / std::max(1., norm);
    double drift = 0.;
    for (int i = 0; i < n; ++i) {
        w[i] -= step * grad[i];
        const double delta = w[i] - initial[i];
        drift += delta * delta;
    }
    *distance = std::sqrt(drift);
    return step * norm;
}

extern "C" void train_one(int kind, double* w, const double* x, int index, double target) {
    if (index < 0 || index >= K) return;
    double out[K], grad[Max];
    forward(kind, w, x, out, index, grad);
    const int size = (kind ? Tcn : Gru) + Head;
    // Huber loss in horizon-scaled units, with a global gradient norm cap.
    const double error = std::clamp(out[index] - target, -1., 1.);
    double squared = 0;
    for (int i = 0; i < size; ++i) squared += grad[i]*grad[i];
    const double step = .005 * error / std::max(1., std::abs(error)*std::sqrt(squared));
    for (int i = 0; i < size; ++i) w[i] -= step * grad[i];
}

// Two independent three-class readouts share a new encoder per architecture.
// The neutral logit is fixed at zero. Compute both derivatives at the same
// weights, then take one clipped cross-entropy step through the entire model.
extern "C" void train_event(int kind, double* w, const double* x, int pair, int outcome) {
    if (pair < 0 || pair >= K/2 || outcome < 0 || outcome > 2) return;
    const int i = 2*pair;
    double out[K], up[Max], down[Max];
    forward(kind, w, x, out, i, up);
    forward(kind, w, x, out, i+1, down);
    const double top = std::max({0., out[i], out[i+1]});
    const double a = std::exp(out[i] - top), b = std::exp(out[i+1] - top);
    const double total = a + b + std::exp(-top);
    const double du = a/total - (outcome == 0);
    const double dd = b/total - (outcome == 1);
    const int size = (kind ? Tcn : Gru) + Head;
    double squared = 0;
    for (int j = 0; j < size; ++j) {
        up[j] = du * up[j] + dd * down[j];
        squared += up[j]*up[j];
    }
    const double step = .02 / std::max(1., std::sqrt(squared));
    for (int j = 0; j < size; ++j) w[j] -= step * up[j];
}
