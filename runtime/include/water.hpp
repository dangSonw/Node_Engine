#pragma once
#include "scene.hpp"
#include <array>
namespace rt {
struct WaterField {
    static constexpr int size=16;
    std::array<glm::vec4,size*size> displacement{};
    float period=1;
    WaterField(const Json&,double time);
    glm::vec4 sample(float x,float z) const;
};
struct WaterUniforms {
    glm::vec4 parameters{0};
    std::array<glm::vec4,WaterField::size*WaterField::size> cells{};
};
void ApplyWaterBuoyancy(Ctx&,double time);
}
