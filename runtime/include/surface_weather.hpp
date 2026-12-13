#pragma once
#include <glm/vec4.hpp>
#include <algorithm>
#include <array>
#include <cstdint>

namespace rt {
inline constexpr std::uint32_t MaxSurfaceZones=8;

struct SurfaceRegion {
    glm::vec4 bounds{}; // min X, min Z, max X, max Z
    double amount=0;
};

// One immutable snapshot per view or physics step. Match shader precision
// at shared edges so a contact on the edge belongs to the same rectangle.
struct SurfaceLevels {
    double background=0;
    std::uint32_t count=0;
    std::array<SurfaceRegion,MaxSurfaceZones> regions{};

    double at(double x,double z) const {
        const float px=float(x), pz=float(z);
        for(std::uint32_t i=0;i<count;++i) {
            const auto& b=regions[i].bounds;
            if(px>=b.x && pz>=b.y && px<b.z && pz<b.w) return regions[i].amount;
        }
        return background;
    }
    double maximum() const {
        double amount=background;
        for(std::uint32_t i=0;i<count;++i) amount=std::max(amount,regions[i].amount);
        return amount;
    }
};
}
