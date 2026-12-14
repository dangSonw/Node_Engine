#pragma once
#include "scene.hpp"
#include <SDL3/SDL.h>
#include <deque>
namespace rt {
class Display;
struct Weather;
class SceneEffects {
    struct Particle {glm::vec3 p,v; double born; bool bounced=false;};
    struct TrailPoint {glm::vec3 p; double born;};
    struct Emitter {
        std::vector<Particle> particles;
        std::deque<TrailPoint> trail;
        double previous=-1, carry=0;
        uint32_t sequence=0;
        glm::vec3 last_position{0};
    };
    std::map<std::string,Emitter> emitters;
    std::map<std::string,glm::ivec2> sprite_grids;
    SDL_GPUDevice* gpu;
    SDL_GPUSampler* nearest=nullptr;
    SDL_GPUGraphicsPipeline* sprites=nullptr;
    SDL_GPUGraphicsPipeline* volume=nullptr;
    SDL_GPUGraphicsPipeline* precipitation=nullptr;
    SDL_GPUTextureFormat format;
public:
    SceneEffects(SDL_GPUDevice*,SDL_GPUTextureFormat);
    ~SceneEffects();
    void render(Display&,SDL_GPUCommandBuffer*,SDL_GPUTexture*,const Json&,const Weather&,Ctx&,glm::mat4,glm::mat4);
};
}
