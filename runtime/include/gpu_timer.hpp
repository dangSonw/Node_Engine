#pragma once
#include <SDL3/SDL.h>
#include <array>
#include <memory>
#include <optional>

namespace rt {
class GpuTimer {
    struct Impl;
    std::unique_ptr<Impl> impl;
public:
    explicit GpuTimer(SDL_GPUDevice*);
    ~GpuTimer();
    void collect();
    bool begin(SDL_GPUCommandBuffer*);
    void begin_animation(SDL_GPUCommandBuffer*);
    void mark(SDL_GPUCommandBuffer*,unsigned index);
    void submit(SDL_GPUCommandBuffer*);
    std::optional<std::array<double,3>> result;
    double animation_ms=0;
};
}
