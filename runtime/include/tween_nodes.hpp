#pragma once
#include "smart_nodes.hpp"
#include <charconv>

namespace rt {
// The graph supplies the clock so seeking, pausing and replaying use the same timeline.
inline double TweenPhase(double time, double delay, double duration, const std::string& playback,
                         const std::string& curve, Vec4 controls) {
    if (duration <= 0) throw std::runtime_error("Tween duration must be positive");
    const double cycles = finite(std::max(0., finite(time - delay)) / duration);
    double phase;
    if (playback == "once") phase = std::min(1., cycles);
    else if (playback == "loop") phase = std::fmod(cycles, 1.);
    else if (playback == "ping-pong") phase = 1. - std::abs(std::fmod(cycles, 2.) - 1.);
    else throw std::runtime_error("Tween playback must be once, loop or ping-pong");
    return finite(motion::ease(phase, curve, controls));
}

namespace motion {
inline std::string css_number(double value) {
    if (std::abs(finite(value)) > 1'000'000) throw std::runtime_error("Widget transform exceeds range");
    char buffer[32];
    const auto result = std::to_chars(buffer, buffer + sizeof buffer, value, std::chars_format::fixed, 6);
    if (result.ec != std::errc{}) throw std::runtime_error("Cannot format widget transform");
    return {buffer, result.ptr};
}
}

inline void TweenWidget(Ctx& ctx, const std::string& widget, const std::string& element,
                        double progress, Vec2 startOffset, Vec2 endOffset, Vec2 startScale, Vec2 endScale,
                        double startAngle, double endAngle, double startOpacity, double endOpacity) {
    // Keep overshoot from easing curves for transforms. Only opacity has a hard [0, 1] range.
    auto mix = [progress](double a, double b) { return finite(std::lerp(a, b, progress)); };
    using motion::css_number;
    const auto transform = "translate(" + css_number(mix(startOffset.x, endOffset.x)) + "px, " +
        css_number(mix(startOffset.y, endOffset.y)) + "px) rotate(" + css_number(mix(startAngle, endAngle)) +
        "deg) scale(" + css_number(mix(startScale.x, endScale.x)) + ", " +
        css_number(mix(startScale.y, endScale.y)) + ")";
    const auto opacity = css_number(std::clamp(mix(startOpacity, endOpacity), 0., 1.));
    SetWidgetStyle(ctx, widget, element, "transform", transform);
    SetWidgetStyle(ctx, widget, element, "opacity", opacity);
}
} // namespace rt
