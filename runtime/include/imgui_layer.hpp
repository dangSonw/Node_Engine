#pragma once
#include <SDL3/SDL.h>
struct ImGuiContext;
namespace rt {
class ImGuiLayer {
public:
    ImGuiLayer(SDL_GPUDevice*,SDL_Window*);
    ~ImGuiLayer();
    ImGuiLayer(const ImGuiLayer&)=delete;
    ImGuiLayer& operator=(const ImGuiLayer&)=delete;
    void input(const SDL_Event&);
protected:
    ImGuiContext* imgui=nullptr;
    void begin_frame();
    void draw(SDL_GPUCommandBuffer*,SDL_GPUTexture*);
};
}
