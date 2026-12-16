// Double-precision sequential contact projection, matching
// surface/hair_cloth.py. All indices, rest lengths and masses come from the
// checked Python solver.
#include <algorithm>
#include <cmath>
#include <cstdint>

namespace {
constexpr double eps = 1e-11;
struct Vec {
  double x, y, z;
  Vec operator+(Vec b) const { return {x + b.x, y + b.y, z + b.z}; }
  Vec operator-(Vec b) const { return {x - b.x, y - b.y, z - b.z}; }
  Vec operator*(double b) const { return {x * b, y * b, z * b}; }
  double dot(Vec b) const { return x * b.x + y * b.y + z * b.z; }
  Vec cross(Vec b) const {
    return {y * b.z - z * b.y, z * b.x - x * b.z, x * b.y - y * b.x};
  }
  double length() const { return std::sqrt(dot(*this)); }
};
Vec low(Vec a, Vec b) {
  return {std::min(a.x, b.x), std::min(a.y, b.y), std::min(a.z, b.z)};
}
Vec high(Vec a, Vec b) {
  return {std::max(a.x, b.x), std::max(a.y, b.y), std::max(a.z, b.z)};
}
Vec cell(Vec p) {
  return {std::floor(p.x / .035), std::floor(p.y / .035),
          std::floor(p.z / .035)};
}
struct Box {
  Vec lo, hi;
  bool valid() const {
    Vec n = cell(hi) - cell(lo);
    return (n.x + 1) * (n.y + 1) * (n.z + 1) <= 4096;
  }
  bool overlaps(Box b) const {
    return lo.z <= b.hi.z && hi.z >= b.lo.z && lo.y <= b.hi.y &&
           hi.y >= b.lo.y && lo.x <= b.hi.x && hi.x >= b.lo.x;
  }
};
struct Face {
  Vec a, b, c;
  Vec normal() const { return (b - a).cross(c - a); }
  Vec at(Vec w) const { return a * w.x + b * w.y + c * w.z; }
  Box bounds() const { return {low(low(a, b), c), high(high(a, b), c)}; }
  bool nearest(Vec p, Vec &w) const {
    Vec u = b - a, v = c - a, d = p - a;
    double aa = u.dot(u), bb = u.dot(v), cc = v.dot(v), det = aa * cc - bb * bb;
    if (det <= eps * eps)
      return false;
    double r = (d.dot(u) * cc - d.dot(v) * bb) / det,
           s = (d.dot(v) * aa - d.dot(u) * bb) / det;
    w = {1 - r - s, r, s};
    if (std::min({w.x, w.y, w.z}) >= 0)
      return true;
    double best = INFINITY;
    auto edge = [&](Vec x, Vec y, Vec left, Vec right) {
      Vec e = y - x;
      double t =
          std::clamp((p - x).dot(e) / std::max(e.dot(e), eps * eps), 0., 1.);
      Vec delta = p - (x + e * t);
      double dist = delta.dot(delta);
      if (dist < best) {
        best = dist;
        w = left * (1 - t) + right * t;
      }
    };
    Vec A{1, 0, 0}, B{0, 1, 0}, C{0, 0, 1};
    edge(a, b, A, B);
    edge(b, c, B, C);
    edge(c, a, C, A);
    return true;
  }
};
struct Hit {
  Vec weights, normal;
  double depth = 1e-9;
  int face = -1;
};
void test(Vec p, Vec prev, Face t, Face old, double radius, int j, Hit &best) {
  Vec n = t.normal(), n0 = old.normal(), w;
  double size = n.length();
  if (size < eps || !t.nearest(p, w))
    return;
  n = n * (1 / size);
  double d0 = (prev - old.a).dot(n0) / std::max(n0.length(), eps),
         d1 = (p - t.a).dot(n);
  if (d0 * d1 < 0 && std::abs(d0 - d1) > eps) {
    double f = d0 / (d0 - d1);
    Vec q = prev + (p - prev) * f, weights;
    Face mid{old.a + (t.a - old.a) * f, old.b + (t.b - old.b) * f,
             old.c + (t.c - old.c) * f};
    if (mid.nearest(q, weights) &&
        (mid.at(weights) - q).length() <= std::max(radius * .25, 1e-8)) {
      if (d0 < 0)
        n = n * (-1);
      double depth = radius - (p - t.at(weights)).dot(n);
      if (depth > best.depth)
        best = {weights, n, depth, j};
      return;
    }
  }
  Vec diff = p - t.at(w);
  double len = diff.length(), depth = radius - (len <= eps ? 0 : len);
  if (depth > best.depth)
    best = {w, len <= eps ? n * (d0 < 0 ? -1 : 1) : diff * (1 / len), depth, j};
}
struct Triangle {
  int32_t a, b, c;
  Face get(const Vec *v) const { return {v[a], v[b], v[c]}; }
};
struct Edge {
  double a, b, rest, divisor;
};
} // namespace

// Project one substep. Anchors are stations, then segment midpoints. Refresh
// affected face positions before the next impulse, including shared edges.
extern "C" int project_step(Vec *x, const Vec *old, const double *mass,
                            int hair, int stations, const double *radius,
                            const Triangle *tri, int faces, const Edge *edges,
                            int count, int iterations, double *stats) {
  if (hair < 1 || hair > 512 || stations < 2 || faces < 1 || faces > 900)
    return -1;
  Box boxes[900];
  Vec *cloth = x + hair;
  const Vec *before = old + hair;
  for (int iter = 0; iter < std::max(1, iterations); iter++) {
    for (int i = 0; iterations && i < count; i++) {
      auto edge = edges[i];
      int a = int(edge.a), b = int(edge.b);
      Vec diff = x[a] - x[b];
      double len = diff.length();
      Vec delta =
          diff * (((edge.rest - len) / edge.divisor) / std::max(len, eps));
      x[a] = x[a] + delta * mass[a];
      x[b] = x[b] - delta * mass[b];
    }
    for (int j = 0; j < faces; j++) {
      Box a = tri[j].get(cloth).bounds(), b = tri[j].get(before).bounds();
      boxes[j] = {low(a.lo, b.lo), high(a.hi, b.hi)};
      if (!boxes[j].valid())
        return -1;
    }
    // Keep a conservative bound for vertices displaced by earlier impulses.
    double padding = 2e-8;
    int anchor = 0;
    for (int mid = 0; mid < 2; mid++)
      for (int i = 0; i < hair; i++) {
        if (mid && (i + 1) % stations == 0)
          continue;
        Vec p = (x[i] + x[i + mid]) * .5, prev = (old[i] + old[i + mid]) * .5;
        double r = radius[anchor++], margin = r + padding;
        Vec pad{margin, margin, margin};
        Box sweep{low(p, prev) - pad, high(p, prev) + pad};
        if (!sweep.valid())
          return -1;
        Hit hit{};
        for (int j = 0; j < faces; j++)
          if (sweep.overlaps(boxes[j])) {
            stats[0]++;
            test(p, prev, tri[j].get(cloth), tri[j].get(before), r, j, hit);
          }
        if (hit.face < 0)
          continue;
        if (!iterations) {
          if (mass[i] + mass[i + mid] == 0)
            return -2;
          continue;
        }
        auto [a, b, c] = tri[hit.face];
        Vec w = hit.weights;
        Vec cw{mass[hair + a] * w.x, mass[hair + b] * w.y,
               mass[hair + c] * w.z};
        double h0 = mass[i] * (mid ? .5 : 1), h1 = mid ? mass[i + 1] * .5 : 0;
        double total = (h0 + h1) * (mid ? .5 : 1) + cw.dot(w);
        if (total <= eps)
          continue;
        double mag = hit.depth / total;
        Vec delta = hit.normal * mag;
        x[i] = x[i] + delta * h0;
        if (mid)
          x[i + 1] = x[i + 1] + delta * h1;
        cloth[a] = cloth[a] - delta * cw.x;
        cloth[b] = cloth[b] - delta * cw.y;
        cloth[c] = cloth[c] - delta * cw.z;
        padding += mag * std::max({cw.x, cw.y, cw.z});
        stats[1]++;
        stats[2] += mag * (h0 + h1);
        stats[3] += mag * (cw.x + cw.y + cw.z);
      }
  }
  return 0;
}
