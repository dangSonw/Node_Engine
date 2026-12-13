#include "gpu_timer.hpp"
#include <vulkan/vulkan_core.h>
#include <cstdint>
#include <stdexcept>

namespace rt {
struct GpuTimer::Impl {
    SDL_GPUDevice* gpu;
    SDL_GPUFence* fence=nullptr;
    VkDevice device=VK_NULL_HANDLE;
    VkQueryPool pool=VK_NULL_HANDLE;
    VkCommandBuffer (*command)(SDL_GPUCommandBuffer*)=nullptr;
    PFN_vkCmdResetQueryPool reset=nullptr;
    PFN_vkCmdWriteTimestamp timestamp=nullptr;
    PFN_vkGetQueryPoolResults results=nullptr;
    PFN_vkDestroyQueryPool destroy=nullptr;
    unsigned bits=0;
    double period=0;
    unsigned frames=0;
    bool animation=false;
    explicit Impl(SDL_GPUDevice* gpu):gpu(gpu) {
        const auto props=SDL_GetGPUDeviceProperties(gpu);
        bits=static_cast<unsigned>(SDL_GetNumberProperty(props,"node.vulkan.timestamp_bits",0));
        period=SDL_GetFloatProperty(props,"node.vulkan.timestamp_period",0);
        if(!bits || bits>64 || period<=0) return;
        device=static_cast<VkDevice>(SDL_GetPointerProperty(props,"node.vulkan.device",nullptr));
        command=reinterpret_cast<decltype(command)>(SDL_GetPointerProperty(props,"node.vulkan.command",nullptr));
        auto proc=reinterpret_cast<PFN_vkGetDeviceProcAddr>(SDL_GetPointerProperty(props,"node.vulkan.proc",nullptr));
        if(!device || !command || !proc) return;
        auto create=reinterpret_cast<PFN_vkCreateQueryPool>(proc(device,"vkCreateQueryPool"));
        reset=reinterpret_cast<PFN_vkCmdResetQueryPool>(proc(device,"vkCmdResetQueryPool"));
        timestamp=reinterpret_cast<PFN_vkCmdWriteTimestamp>(proc(device,"vkCmdWriteTimestamp"));
        results=reinterpret_cast<PFN_vkGetQueryPoolResults>(proc(device,"vkGetQueryPoolResults"));
        destroy=reinterpret_cast<PFN_vkDestroyQueryPool>(proc(device,"vkDestroyQueryPool"));
        if(!create || !reset || !timestamp || !results || !destroy) return;
        VkQueryPoolCreateInfo info{};
        info.sType=VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO;
        info.queryType=VK_QUERY_TYPE_TIMESTAMP; info.queryCount=6;
        if(create(device,&info,nullptr,&pool)!=VK_SUCCESS) pool=VK_NULL_HANDLE;
    }
    ~Impl() {
        if(fence) {
            SDL_WaitForGPUFences(gpu,true,&fence,1);
            SDL_ReleaseGPUFence(gpu,fence);
        }
        if(pool) destroy(device,pool,nullptr);
    }
};
GpuTimer::GpuTimer(SDL_GPUDevice* gpu):impl(std::make_unique<Impl>(gpu)) {}
GpuTimer::~GpuTimer()=default;
void GpuTimer::collect() {
    auto& i=*impl;
    if(i.fence) {
        if(!SDL_QueryGPUFence(i.gpu,i.fence)) return;
        uint64_t values[6]{};
        if(i.results(i.device,i.pool,0,i.animation?6:4,sizeof(values),values,sizeof(uint64_t),VK_QUERY_RESULT_64_BIT)==VK_SUCCESS) {
            std::array<double,3> ms;
            const uint64_t mask=i.bits==64?UINT64_MAX:(uint64_t(1)<<i.bits)-1;
            for(unsigned j=0;j<3;++j) ms[j]=double((values[j+1]-values[j])&mask)*i.period/1000000.;
            result=ms;
            animation_ms=i.animation ? double((values[5]-values[4])&mask)*i.period/1000000. : 0.;
        }
        SDL_ReleaseGPUFence(i.gpu,i.fence); i.fence=nullptr;
    }
}
bool GpuTimer::begin(SDL_GPUCommandBuffer* command) {
    auto& i=*impl;
    collect();
    if(!i.pool || i.fence || i.frames++%8!=0) return false;
    i.animation=false;
    const auto native=i.command(command);
    i.reset(native,i.pool,0,4);
    i.timestamp(native,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,i.pool,0);
    return true;
}
void GpuTimer::begin_animation(SDL_GPUCommandBuffer* command) {
    // The upload buffer is submitted first. Its two independent queries are
    // ready when the graphics fence for this sample signals.
    auto& i=*impl;
    i.animation=true;
    const auto native=i.command(command);
    i.reset(native,i.pool,4,2);
    i.timestamp(native,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,i.pool,4);
}
void GpuTimer::mark(SDL_GPUCommandBuffer* command,unsigned index) {
    impl->timestamp(impl->command(command),VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,impl->pool,index);
}
void GpuTimer::submit(SDL_GPUCommandBuffer* command) {
    impl->fence=SDL_SubmitGPUCommandBufferAndAcquireFence(command);
    if(!impl->fence) throw std::runtime_error(SDL_GetError());
}
}
