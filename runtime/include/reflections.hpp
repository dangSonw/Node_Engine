#pragma once
#include "scene.hpp"
#include <SDL3/SDL.h>
#include <array>
namespace rt {
class Display;
struct AnimationUploads;
struct WaterUniforms;
struct Atmosphere;
class Reflections {
    SDL_GPUDevice* gpu;
    SDL_GPUSampler *linear=nullptr,*nearest=nullptr;
    SDL_GPUGraphicsPipeline *mirror=nullptr,*downsample=nullptr,*resolve=nullptr;
    SDL_GPUTexture *planar=nullptr,*mirror_depth=nullptr;
    std::array<SDL_GPUTexture*,2> pyramid{},history{};
    Uint32 width=0,height=0,mirror_divisor=0;
    unsigned output=0;
    bool valid=false,mirror_enabled=false;
    glm::mat4 mirror_vp{1};
    glm::vec4 mirror_plane{0};
    double mirror_time=-1;
    glm::mat4 previous{1};
    glm::vec4 last_plane{0};
    std::string last_id;
    void release_targets();
    void resize(Uint32,Uint32,Uint32 divisor);
public:
    explicit Reflections(SDL_GPUDevice*);
    ~Reflections();
    SDL_GPUTexture* render(Display&,AnimationUploads&,SDL_GPUCommandBuffer*,SDL_GPUTexture*,const Json&,const Json&,
        const Atmosphere&,const WaterUniforms&,const std::vector<RenderEntity>&,glm::mat4 view,glm::mat4 projection,double time);
};
}
