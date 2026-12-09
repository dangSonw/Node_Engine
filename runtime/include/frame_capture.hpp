#pragma once
#include <SDL3/SDL.h>
#include <filesystem>
#include <vector>

namespace rt {
class FrameCapture {
    struct Readback {
        std::filesystem::path path;
        SDL_GPUTransferBuffer* buffer;
        Uint32 width,height;
        SDL_PixelFormat format;
    };
    SDL_GPUDevice* gpu;
    std::vector<Readback> copies;
public:
    explicit FrameCapture(SDL_GPUDevice* device):gpu(device){}
    ~FrameCapture();
    void read(SDL_GPUCommandBuffer*,SDL_GPUTexture*,Uint32,Uint32,SDL_PixelFormat,const std::filesystem::path&);
    void submit(SDL_GPUCommandBuffer*);
};
}
