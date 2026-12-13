#pragma once
#include "scene.hpp"
#include <SDL3/SDL.h>
#include <array>
#include <cstddef>
#include <unordered_map>

namespace rt {
class TemporalAA {
    SDL_GPUDevice* gpu;
    SDL_GPUGraphicsPipeline* resolve_pipeline=nullptr;
    SDL_GPUSampler *linear=nullptr,*nearest=nullptr;
    std::array<SDL_GPUTexture*,2> history{};
    Uint32 width=0,height=0;
    unsigned output=0;
    glm::mat4 previous_vp{1},current_vp{1},last_projection{1},last_pose{1};
    std::string last_camera;
    double last_time=0;
    glm::vec2 last_wind{0};
    std::unordered_map<std::string,glm::mat4> previous_models;
public:
    explicit TemporalAA(SDL_GPUDevice* device):gpu(device) {}
    TemporalAA(const TemporalAA&)=delete;
    TemporalAA& operator=(const TemporalAA&)=delete;
    ~TemporalAA();
    SDL_GPUTexture* motion=nullptr;
    uint64_t frames=0;
    void initialize(Uint32,Uint32);
    glm::mat4 begin(const std::string& camera,const glm::mat4& view,const glm::mat4& projection,double time);
    // A 4 KiB SDL Vulkan uniform block also contains the camera and UV/wind data.
    static constexpr size_t batch_limit=62;
    struct Previous {
        glm::mat4 vp;
        glm::vec4 wind;
        glm::mat4 models[batch_limit];
    };
    static_assert(offsetof(Previous,models)==80, "Previous must match the Mesh.vert.hlsl constant buffer");
    void previous(Previous&,size_t index,const RenderEntity&) const;
    SDL_GPUTexture* resolve(SDL_GPUCommandBuffer*,SDL_GPUTexture*,const std::vector<RenderEntity>&,glm::vec2);
};
}
