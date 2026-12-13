#pragma once
#include <SDL3/SDL.h>
#include <glm/glm.hpp>
#include "scene.hpp"

namespace rt {
class Display;
struct AnimationUploads;
struct GpuMesh;
SDL_GPUShader* LoadDisplayShader(SDL_GPUDevice*,const char*,SDL_GPUShaderStage,uint32_t,
                                 uint32_t samplers=0,uint32_t storage_buffers=0);

struct ShadowUniforms {
    glm::mat4 matrices[3]{};
    glm::vec4 splits{0};
    glm::vec4 view_depth{0};
    glm::vec4 settings{-1,0,0,0}; // light index, atlas texel, bias, debug
    glm::mat4 shelter{0}; // Orthographic projection along precipitation, zero when dry.
    static constexpr int MaxLights=32;
    glm::ivec4 count{0};
    struct Light {
        glm::vec4 direction_intensity{},color_kind{},cone{};
    };
    Light lights[MaxLights]{};
};
class ShadowMap {
    SDL_GPUDevice* gpu;
    double cache_time=-1;
    glm::mat4 cache_view{1},cache_projection{1};
    glm::vec3 cache_light{0};
    float cache_range=0;
    ShadowUniforms cached{};
protected:
    SDL_GPUGraphicsPipeline* pipeline=nullptr;
public:
    SDL_GPUTexture* atlas=nullptr;
    SDL_GPUSampler* sampler=nullptr;
    const int side;
    ShadowMap(SDL_GPUDevice*,int resolution,bool single_tile=false);
    ~ShadowMap();
    void render(Display&,AnimationUploads&,SDL_GPUCommandBuffer*,const std::vector<RenderEntity>&,
                glm::mat4 view,glm::mat4 projection,glm::vec3 direction,float range,ShadowUniforms&,double time,int refresh_hz);
};

// One depth tile shared by the weather particles and the surface shader.
class WeatherShelter : public ShadowMap {
    struct Caster {
        const GpuMesh* mesh;
        glm::mat4 model;
        bool opaque_override;
        bool operator==(const Caster&) const = default;
    };
    std::vector<Caster> current, previous;
public:
    glm::mat4 projection{0};
    explicit WeatherShelter(SDL_GPUDevice* gpu):ShadowMap(gpu,512,true) {}
    void update(Display&,SDL_GPUCommandBuffer*,const std::vector<RenderEntity>&,
                glm::vec3 eye,glm::vec3 fall,const std::string& water);
};
}
