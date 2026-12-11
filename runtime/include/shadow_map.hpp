#pragma once
#include <SDL3/SDL.h>
#include <glm/glm.hpp>
#include "scene.hpp"

namespace rt {
class Display;
SDL_GPUShader* LoadDisplayShader(SDL_GPUDevice*,const char*,SDL_GPUShaderStage,uint32_t,uint32_t samplers=0);

struct ShadowUniforms {
    glm::mat4 matrices[3]{};
    glm::vec4 splits{0};
    glm::vec4 view_depth{0};
    glm::vec4 settings{-1,0,0,0}; // light index, atlas texel, bias, debug
    glm::vec4 cones[4]{}; // spotlight outward direction and cos(outer angle)
};
class ShadowMap {
    SDL_GPUDevice* gpu;
    SDL_GPUGraphicsPipeline* pipeline=nullptr;
    double cache_time=-1;
    glm::mat4 cache_view{1},cache_projection{1};
    glm::vec3 cache_light{0};
    float cache_range=0;
    ShadowUniforms cached{};
public:
    SDL_GPUTexture* atlas=nullptr;
    SDL_GPUSampler* sampler=nullptr;
    const int side;
    ShadowMap(SDL_GPUDevice*,int resolution);
    ~ShadowMap();
    void render(Display&,SDL_GPUCommandBuffer*,const std::vector<RenderEntity>&,
                glm::mat4 view,glm::mat4 projection,glm::vec3 direction,float range,ShadowUniforms&,double time,int refresh_hz);
};
}
