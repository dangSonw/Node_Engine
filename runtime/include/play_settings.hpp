#pragma once
#include "imgui_layer.hpp"
#include "values.hpp"
namespace rt {
struct Ctx;
class PlaySettings : public ImGuiLayer {
public:
    PlaySettings(SDL_GPUDevice*,SDL_Window*,const Json&,int fps,bool vsync,double scale,bool muted);
    void render(const Ctx&,SDL_GPUCommandBuffer*,SDL_GPUTexture*);
    Json scene;
    int fps;
    bool vsync, muted;
    float scale;
    bool open=true, close_requested=false, presentation_changed=false;
private:
    Json saved_atmosphere;
    void environment(const Ctx&);
    void graphics();
    void quality();
};
}
