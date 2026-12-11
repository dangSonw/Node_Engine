#include "imgui_layer.hpp"
#include <imgui.h>
#include <imgui_impl_sdl3.h>
#include <imgui_impl_sdlgpu3.h>
#include <stdexcept>

namespace rt {
ImGuiLayer::ImGuiLayer(SDL_GPUDevice* gpu,SDL_Window* window) {
    IMGUI_CHECKVERSION();
    imgui=ImGui::CreateContext();
    ImGui::SetCurrentContext(imgui);
    ImGui::GetIO().IniFilename=nullptr;
    ImGui::GetIO().LogFilename=nullptr;
    ImGui::GetIO().ConfigFlags|=ImGuiConfigFlags_NoMouseCursorChange;
    ImGui_ImplSDLGPU3_InitInfo info{};
    info.Device=gpu;
    info.ColorTargetFormat=SDL_GetGPUSwapchainTextureFormat(gpu,window);
    if(!ImGui_ImplSDL3_InitForSDLGPU(window)) {
        ImGui::DestroyContext(imgui);
        throw std::runtime_error("Cannot initialize overlay input");
    }
    if(!ImGui_ImplSDLGPU3_Init(&info)) {
        ImGui_ImplSDL3_Shutdown();
        ImGui::DestroyContext(imgui);
        throw std::runtime_error("Cannot initialize GPU overlay");
    }
}
ImGuiLayer::~ImGuiLayer() {
    ImGui::SetCurrentContext(imgui);
    ImGui_ImplSDLGPU3_Shutdown();
    ImGui_ImplSDL3_Shutdown();
    ImGui::DestroyContext(imgui);
}
void ImGuiLayer::input(const SDL_Event& event) {
    ImGui::SetCurrentContext(imgui);
    ImGui_ImplSDL3_ProcessEvent(&event);
}
void ImGuiLayer::begin_frame() {
    ImGui::SetCurrentContext(imgui);
    ImGui_ImplSDLGPU3_NewFrame();
    ImGui_ImplSDL3_NewFrame();
    ImGui::NewFrame();
}
void ImGuiLayer::draw(SDL_GPUCommandBuffer* command,SDL_GPUTexture* target) {
    ImGui::Render();
    auto* data=ImGui::GetDrawData();
    if(!data || !data->TotalVtxCount) return;
    ImGui_ImplSDLGPU3_PrepareDrawData(data,command);
    SDL_GPUColorTargetInfo color{};
    color.texture=target; color.load_op=SDL_GPU_LOADOP_LOAD; color.store_op=SDL_GPU_STOREOP_STORE;
    auto* pass=SDL_BeginGPURenderPass(command,&color,1,nullptr);
    if(!pass) throw std::runtime_error(SDL_GetError());
    ImGui_ImplSDLGPU3_RenderDrawData(data,command,pass);
    SDL_EndGPURenderPass(pass);
}
}
