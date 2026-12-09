#pragma once
#include "scene.hpp"
#include <SDL3/SDL.h>
struct ImGuiContext;
namespace rt {
struct Ctx;
class SceneGizmo {
public:
    SceneGizmo(SDL_GPUDevice*,SDL_Window*);
    ~SceneGizmo();
    void configure(Ctx&,const Json&);
    void input(const SDL_Event&);
    void render(Ctx&,SDL_GPUCommandBuffer*,SDL_GPUTexture*,const glm::mat4&,const glm::mat4&);
    void cancel(Ctx&);
    bool active() const { return grid || (tool!="Select" && !entity.id.empty()); }
    bool shows_grid() const { return grid; }
    float spacing() const { return float(step); }
    bool over=false;
    Json result;
private:
    SDL_GPUDevice* gpu;
    ImGuiContext* imgui=nullptr;
    EntityRef entity;
    std::string tool="Select";
    double step=1;
    bool local=false, grid=false, snap=false, dragging=false;
    Entity before;
};
}
