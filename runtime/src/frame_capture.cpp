#include "frame_capture.hpp"
#include <fstream>
#include <limits>
#include <memory>
#include <stdexcept>

namespace rt {
namespace {
void check(bool ok) { if(!ok) throw std::runtime_error(SDL_GetError()); }
}

FrameCapture::~FrameCapture() {
    for(auto& copy:copies) if(copy.buffer) SDL_ReleaseGPUTransferBuffer(gpu,copy.buffer);
}

void FrameCapture::read(SDL_GPUCommandBuffer* command,SDL_GPUTexture* texture,Uint32 w,Uint32 h,
                        SDL_PixelFormat format,const std::filesystem::path& path) {
    const auto bytes=Uint64(w)*h*(format==SDL_PIXELFORMAT_RGBA64_FLOAT?8:4);
    if(bytes>std::numeric_limits<Uint32>::max()) throw std::runtime_error("Frame capture exceeds the GPU transfer size limit");
    copies.push_back({path,nullptr,w,h,format});
    SDL_GPUTransferBufferCreateInfo info{SDL_GPU_TRANSFERBUFFERUSAGE_DOWNLOAD,Uint32(bytes),0};
    auto& copy=copies.back();
    copy.buffer=SDL_CreateGPUTransferBuffer(gpu,&info);
    check(copy.buffer!=nullptr);
    auto* pass=SDL_BeginGPUCopyPass(command);
    check(pass!=nullptr);
    SDL_GPUTextureRegion source{};
    source.texture=texture; source.w=w; source.h=h; source.d=1;
    SDL_GPUTextureTransferInfo dest{};
    dest.transfer_buffer=copy.buffer; dest.pixels_per_row=w; dest.rows_per_layer=h;
    SDL_DownloadFromGPUTexture(pass,&source,&dest);
    SDL_EndGPUCopyPass(pass);
}

void FrameCapture::submit(SDL_GPUCommandBuffer* command) {
    if(copies.empty()) {
        check(SDL_SubmitGPUCommandBuffer(command));
        return;
    }
    auto* fence=SDL_SubmitGPUCommandBufferAndAcquireFence(command);
    check(fence!=nullptr);
    const bool ready=SDL_WaitForGPUFences(gpu,true,&fence,1);
    SDL_ReleaseGPUFence(gpu,fence);
    check(ready);
    for(const auto& copy:copies) {
        auto* pixels=SDL_MapGPUTransferBuffer(gpu,copy.buffer,false);
        check(pixels!=nullptr);
        auto unmap=[this,&copy](void*){ SDL_UnmapGPUTransferBuffer(gpu,copy.buffer); };
        std::unique_ptr<void,decltype(unmap)> mapped(pixels,unmap);
        if(copy.format==SDL_PIXELFORMAT_UNKNOWN) {
            std::ofstream file(copy.path,std::ios::binary);
            if(!file.write(static_cast<const char*>(pixels),std::streamsize(copy.width)*copy.height*4))
                throw std::runtime_error("Cannot save frame depth samples");
        } else {
            auto* surface=SDL_CreateSurfaceFrom(copy.width,copy.height,copy.format,pixels,copy.width*SDL_BYTESPERPIXEL(copy.format));
            check(surface!=nullptr);
            std::unique_ptr<SDL_Surface,decltype(&SDL_DestroySurface)> owner(surface,SDL_DestroySurface);
            if(copy.format==SDL_PIXELFORMAT_RGBA64_FLOAT) {
                std::ofstream raw(copy.path.parent_path()/"scene.rgba16f",std::ios::binary);
                if(!raw.write(static_cast<const char*>(pixels),std::streamsize(copy.width)*copy.height*8))
                    throw std::runtime_error("Cannot save HDR frame samples");
                owner.reset(SDL_ConvertSurface(surface,SDL_PIXELFORMAT_RGBA32));
                surface=owner.get(); check(surface!=nullptr);
            }
            auto filename=copy.path.u8string();
            check(SDL_SaveBMP(surface,reinterpret_cast<const char*>(filename.c_str())));
        }
    }
}
}
