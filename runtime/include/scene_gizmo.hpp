#pragma once
#include "scene.hpp"
#include "imgui_layer.hpp"
namespace rt {
struct Ctx;
class SceneGizmo : public ImGuiLayer {
public:
    SceneGizmo(SDL_GPUDevice*,SDL_Window*);
    void configure(Ctx&,const Json&);
    void render(Ctx&,SDL_GPUCommandBuffer*,SDL_GPUTexture*,const glm::mat4&,const glm::mat4&);
    void cancel(Ctx&);
    bool active() const { return !cameras.empty() || !lines.empty() || grid || (tool!="Select" && !entity.id.empty()); }
    bool shows_grid() const { return grid; }
    float spacing() const { return float(step); }
    bool over=false;
    Json result;
private:
    EntityRef entity;
    std::string tool="Select";
    double step=1;
    bool local=false, grid=false, snap=false, dragging=false;
    std::vector<std::string> cameras;
    Json lines=Json::array();
    std::string wire_entity;
    bool lens_drag=false;
    double initial_fov=60, camera_aspect=0;
    void overlays(Ctx&,const glm::mat4&,const glm::mat4&);
    Entity before;
};
}
