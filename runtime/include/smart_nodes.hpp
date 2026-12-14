#pragma once
#include "collections.hpp"
#include "ui.hpp"
#include <algorithm>
#include <cmath>
#include <numbers>
#include <string_view>

namespace rt {
namespace motion {
enum class Shape { Sine, Cosine, Triangle, Saw, Square };

inline Shape shape(std::string_view name) {
    if (name == "sine") return Shape::Sine;
    if (name == "cosine") return Shape::Cosine;
    if (name == "triangle") return Shape::Triangle;
    if (name == "saw") return Shape::Saw;
    if (name == "square") return Shape::Square;
    throw std::runtime_error("Waveform must be sine, cosine, triangle, saw or square");
}

inline double sample(Shape type, double angle) {
    if (type == Shape::Sine) return std::sin(angle);
    if (type == Shape::Cosine) return std::cos(angle);
    constexpr double tau = 2.0 * std::numbers::pi;
    double cycle = std::fmod(angle, tau) / tau;
    if (cycle < 0) cycle += 1;
    if (type == Shape::Square) return cycle < 0.5 ? 1 : -1;
    if (type == Shape::Saw) return 2 * cycle - 1;
    return 1 - 4 * std::abs(cycle - 0.5);
}

inline double cubic(double t, double a, double b) {
    const double u = 1 - t;
    return 3 * u * u * t * a + 3 * u * t * t * b + t * t * t;
}

// CSS cubic-bezier specifies x as well as y. Invert the monotone x curve
// with bracketed Newton steps, including flat tangents near the endpoints.
inline double bezier(double x, Vec4 controls) {
    const double a = controls.x, b = controls.z;
    if (a < 0 || a > 1 || b < 0 || b > 1)
        throw std::runtime_error("Bezier x control points must be in [0, 1]");
    if (x == 0 || x == 1) return x;
    double lo = 0, hi = 1, t = x;
    for (int i = 0; i < 40; ++i) {
        const double residual = cubic(t, a, b) - x;
        if (residual == 0 || hi - lo < 1e-12) break;
        if (residual > 0) hi = t;
        else lo = t;
        const double u = 1 - t;
        const double slope = 3 * (a * u * u + 2 * (b - a) * u * t + (1 - b) * t * t);
        const double next = slope > 1e-12 ? t - residual / slope : -1;
        if (slope > 1e-12 && std::abs(residual) <= 1e-12 * slope) break;
        t = i < 8 && lo < next && next < hi ? next : (lo + hi) * 0.5;
    }
    return cubic(t, controls.y, controls.w);
}

inline double ease(double t, std::string_view curve, Vec4 controls) {
    if (curve == "linear") return t;
    if (curve == "smoothstep") return t * t * (3 - 2 * t);
    if (curve == "smootherstep") return t * t * t * (t * (6 * t - 15) + 10);
    if (curve == "in-quad") return t * t;
    if (curve == "out-quad") return t * (2 - t);
    if (curve == "in-out-cubic") {
        const double u = 1 - t;
        return t < 0.5 ? 4 * t * t * t : 1 - 4 * u * u * u;
    }
    if (curve == "out-back") {
        const double u = t - 1;
        return 1 + u * u * (2.70158 * u + 1.70158);
    }
    if (curve == "cubic-bezier") return bezier(t, controls);
    throw std::runtime_error("Unknown Ease Range curve: " + std::string(curve));
}
} // namespace motion

inline double SampleWave(double time, double speed, double phase, double amplitude, double offset,
                         const std::string& waveform) {
    const auto shape = motion::shape(waveform);
    const double angle = finite(time * speed + phase);
    return finite(offset + amplitude * motion::sample(shape, angle));
}

inline Vec3 OscillateVector3(Vec3 base, double time, Vec3 speed, Vec3 phase, Vec3 amplitude,
                            const std::string& waveform) {
    const auto shape = motion::shape(waveform);
    for (int axis = 0; axis < 3; ++axis) {
        if (amplitude[axis] == 0) continue;
        const double angle = finite(time * speed[axis] + phase[axis]);
        base[axis] += amplitude[axis] * motion::sample(shape, angle);
    }
    return finite(base);
}

inline double DampedFloat(double current, double target, double rate, double dt, bool enabled) {
    if (!enabled) return target;
    if (rate < 0 || dt < 0) throw std::runtime_error("Damping rate and delta time must be nonnegative");
    return finite(std::lerp(current, target, -std::expm1(-rate * dt)));
}

inline double EaseRange(double value, double start, double end, double from, double to,
                        const std::string& curve, Vec4 controls) {
    if (start == end) throw std::runtime_error("Ease Range input span cannot be zero");
    const double t = std::clamp(finite(value - start) / finite(end - start), 0.0, 1.0);
    const double eased = finite(motion::ease(t, curve, controls));
    return finite(std::lerp(from, to, eased));
}

inline std::string FormatNumberLabel(double value, double scale, std::int64_t decimals,
                                    const std::string& prefix, const std::string& suffix) {
    constexpr double factors[] = {1, 10, 100, 1000, 10000, 100000, 1000000};
    if (decimals < 0 || decimals > 6) throw std::runtime_error("Decimals must be between 0 and 6");
    const auto units = TruncateToInteger(std::round(finite(value * scale) * factors[decimals]));
    std::string number = FormatInteger(units);
    if (decimals > 0) {
        const std::size_t sign = units < 0 ? 1 : 0;
        const auto digits = static_cast<std::size_t>(decimals);
        if (number.size() <= sign + digits) number.insert(sign, sign + digits + 1 - number.size(), '0');
        number.insert(number.size() - digits, 1, '.');
    }
    StringSize(prefix.size() + number.size() + suffix.size());
    return prefix + number + suffix;
}

inline void SetWidgetState(Ctx& ctx, const std::string& widget, const std::string& element,
                           const std::string& property, bool condition,
                           const std::string& when_true, const std::string& when_false) {
    const auto& value = condition ? when_true : when_false;
    if (property == "text") SetWidgetText(ctx, widget, element, value);
    else SetWidgetStyle(ctx, widget, element, property, value);
}
} // namespace rt
