#include "app_paths.hpp"
#include "display.hpp"
#include "water.hpp"
#include "atmosphere.hpp"
#include "frame_capture.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <glm/gtc/type_ptr.hpp>
#include <cstring>
#include <fstream>
#include <limits>

namespace rt {
static void require(bool okay) { if(!okay) throw std::runtime_error(SDL_GetError()); }
SDL_GPUShader* LoadDisplayShader(SDL_GPUDevice* gpu, const char* filename, SDL_GPUShaderStage stage, uint32_t uniforms, uint32_t samplers) {
    std::filesystem::path path=rt::RuntimeDataRoot()/"shaders"/filename;
    auto encoded=path.u8string();
    size_t length=0; void* bytes=SDL_LoadFile(reinterpret_cast<const char*>(encoded.c_str()),&length);
    if(!bytes) throw std::runtime_error("Cannot read shader: "+path.string());
    SDL_GPUShaderCreateInfo info{};
    info.code_size=length; info.code=static_cast<Uint8*>(bytes); info.entrypoint="main";
    info.format=SDL_GPU_SHADERFORMAT_SPIRV; info.stage=stage; info.num_uniform_buffers=uniforms;
    info.num_samplers=samplers;
    auto* result=SDL_CreateGPUShader(gpu,&info); SDL_free(bytes); require(result!=nullptr); return result;
}
Display::Display() {
    require(SDL_Init(SDL_INIT_VIDEO | SDL_INIT_EVENTS));
    window=SDL_CreateWindow("Node_Engine - Game View",960,640,SDL_WINDOW_RESIZABLE | SDL_WINDOW_HIGH_PIXEL_DENSITY);
    require(window!=nullptr);
    gpu=SDL_CreateGPUDevice(SDL_GPU_SHADERFORMAT_SPIRV,false,nullptr); require(gpu!=nullptr);
    require(SDL_ClaimWindowForGPUDevice(gpu,window));
    require(SDL_SetGPUSwapchainParameters(gpu,window,SDL_GPU_SWAPCHAINCOMPOSITION_SDR_LINEAR,SDL_GPU_PRESENTMODE_VSYNC));
    configure_scene_pipeline(SDL_GetGPUSwapchainTextureFormat(gpu,window));
}
void Display::configure_scene_pipeline(SDL_GPUTextureFormat format) {
    if(scene_format==format) return;
    for(auto slot:{&pipeline,&blend_pipeline,&sky_pipeline,&grid_pipeline}) {
        if(*slot) SDL_ReleaseGPUGraphicsPipeline(gpu,*slot);
        *slot=nullptr;
    }
    scene_format=format;
    auto* vs=LoadDisplayShader(gpu,"Mesh.vert.spv",SDL_GPU_SHADERSTAGE_VERTEX,2);
    auto* fs=LoadDisplayShader(gpu,"Mesh.frag.spv",SDL_GPU_SHADERSTAGE_FRAGMENT,3,4);
    SDL_GPUVertexBufferDescription vb{}; vb.slot=0; vb.pitch=sizeof(Vertex); vb.input_rate=SDL_GPU_VERTEXINPUTRATE_VERTEX;
    SDL_GPUVertexAttribute attrs[5]{};
    attrs[0].location=0; attrs[0].buffer_slot=0; attrs[0].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT3; attrs[0].offset=0;
    attrs[1].location=1; attrs[1].buffer_slot=0; attrs[1].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT4; attrs[1].offset=12;
    attrs[2].location=2; attrs[2].buffer_slot=0; attrs[2].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT2; attrs[2].offset=28;
    attrs[3].location=3; attrs[3].buffer_slot=0; attrs[3].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT; attrs[3].offset=36;
    attrs[4].location=4; attrs[4].buffer_slot=0; attrs[4].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT3; attrs[4].offset=40;
    SDL_GPUColorTargetDescription target_desc{}; target_desc.format=scene_format;
    SDL_GPUGraphicsPipelineCreateInfo info{};
    info.vertex_shader=vs; info.fragment_shader=fs;
    info.vertex_input_state={&vb,1,attrs,5};
    info.primitive_type=SDL_GPU_PRIMITIVETYPE_TRIANGLELIST;
    info.rasterizer_state.fill_mode=SDL_GPU_FILLMODE_FILL;
    info.rasterizer_state.cull_mode=SDL_GPU_CULLMODE_NONE;
    info.multisample_state.sample_count=SDL_GPU_SAMPLECOUNT_1;
    info.depth_stencil_state.enable_depth_test=true; info.depth_stencil_state.enable_depth_write=true;
    info.depth_stencil_state.compare_op=SDL_GPU_COMPAREOP_LESS_OR_EQUAL;
    info.target_info.color_target_descriptions=&target_desc; info.target_info.num_color_targets=1;
    info.target_info.has_depth_stencil_target=true; info.target_info.depth_stencil_format=SDL_GPU_TEXTUREFORMAT_D32_FLOAT;
    pipeline=SDL_CreateGPUGraphicsPipeline(gpu,&info);
    info.depth_stencil_state.enable_depth_write=false;
    auto& blend=target_desc.blend_state;
    blend.enable_blend=true;
    blend.src_color_blendfactor=SDL_GPU_BLENDFACTOR_SRC_ALPHA;
    blend.dst_color_blendfactor=SDL_GPU_BLENDFACTOR_ONE_MINUS_SRC_ALPHA;
    blend.color_blend_op=SDL_GPU_BLENDOP_ADD;
    blend.src_alpha_blendfactor=SDL_GPU_BLENDFACTOR_ONE;
    blend.dst_alpha_blendfactor=SDL_GPU_BLENDFACTOR_ONE_MINUS_SRC_ALPHA;
    blend.alpha_blend_op=SDL_GPU_BLENDOP_ADD;
    blend_pipeline=SDL_CreateGPUGraphicsPipeline(gpu,&info);
    SDL_ReleaseGPUShader(gpu,vs); SDL_ReleaseGPUShader(gpu,fs); require(pipeline && blend_pipeline);
}
Display::~Display() {
    if(gpu) {
        SDL_WaitForGPUIdle(gpu);
        scene_effects.reset();
        reflections.reset();
        shadow_map.reset();
        ray_query.reset();
        gpu_timer.reset();
        if(post_pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,post_pipeline);
        if(post_sampler) SDL_ReleaseGPUSampler(gpu,post_sampler);
        play_settings.reset();
        gizmo.reset();
        ui_renderer.reset();
        if(depth) SDL_ReleaseGPUTexture(gpu,depth);
        if(scaled_color) SDL_ReleaseGPUTexture(gpu,scaled_color);
        deformations.clear(); meshes.clear();
        if(pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,pipeline);
        if(blend_pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,blend_pipeline);
        if(grid_pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,grid_pipeline);
        if(sky_pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,sky_pipeline);
        if(window) SDL_ReleaseWindowFromGPUDevice(gpu,window);
        SDL_DestroyGPUDevice(gpu);
    }
    if(window) SDL_DestroyWindow(window);
    SDL_Quit();
}
static std::shared_ptr<GpuMesh> upload_mesh(SDL_GPUDevice* gpu,const MeshData& mesh,bool editor_geometry) {
    auto result=std::make_shared<GpuMesh>(); result->gpu=gpu;
    const auto vbytes=static_cast<Uint32>(mesh.vertices.size()*sizeof(Vertex));
    const auto ibytes=static_cast<Uint32>(mesh.indices.size()*sizeof(uint32_t));
    SDL_GPUBufferCreateInfo vi{SDL_GPU_BUFFERUSAGE_VERTEX,vbytes,0}, ii{SDL_GPU_BUFFERUSAGE_INDEX,ibytes,0};
    result->vertex=SDL_CreateGPUBuffer(gpu,&vi); result->index=SDL_CreateGPUBuffer(gpu,&ii);
    require(result->vertex && result->index);
    SDL_GPUTransferBufferCreateInfo ti{SDL_GPU_TRANSFERBUFFERUSAGE_UPLOAD,vbytes+ibytes,0};
    auto* transfer=SDL_CreateGPUTransferBuffer(gpu,&ti); require(transfer!=nullptr);
    auto release_transfer=[gpu](SDL_GPUTransferBuffer* value) { SDL_ReleaseGPUTransferBuffer(gpu,value); };
    std::unique_ptr<SDL_GPUTransferBuffer,decltype(release_transfer)> owner(transfer,release_transfer);
    auto* memory=static_cast<char*>(SDL_MapGPUTransferBuffer(gpu,transfer,false)); require(memory!=nullptr);
    std::memcpy(memory,mesh.vertices.data(),vbytes); std::memcpy(memory+vbytes,mesh.indices.data(),ibytes);
    SDL_UnmapGPUTransferBuffer(gpu,transfer);
    auto* command=SDL_AcquireGPUCommandBuffer(gpu); require(command!=nullptr);
    auto cancel=[](SDL_GPUCommandBuffer* value) { SDL_CancelGPUCommandBuffer(value); };
    std::unique_ptr<SDL_GPUCommandBuffer,decltype(cancel)> command_owner(command,cancel);
    auto* copy=SDL_BeginGPUCopyPass(command);
    require(copy!=nullptr);
    SDL_GPUTransferBufferLocation vl{transfer,0}, il{transfer,vbytes};
    SDL_GPUBufferRegion vr{result->vertex,0,vbytes}, ir{result->index,0,ibytes};
    SDL_UploadToGPUBuffer(copy,&vl,&vr,false); SDL_UploadToGPUBuffer(copy,&il,&ir,false);
    SDL_EndGPUCopyPass(copy); require(SDL_SubmitGPUCommandBuffer(command_owner.release()));
    for(size_t i=0;i<mesh.images.size();++i) {
        const auto& image=mesh.images[i];
        const bool mips=std::any_of(mesh.materials.begin(),mesh.materials.end(),[&](const auto& m){return (m.image==i || m.normal_image==i) && m.mipmaps;});
        const bool normal=std::any_of(mesh.materials.begin(),mesh.materials.end(),[&](const auto& m){return m.normal_image==i;});
        SDL_GPUTextureCreateInfo info{};
        info.type=SDL_GPU_TEXTURETYPE_2D; info.format=normal ? SDL_GPU_TEXTUREFORMAT_R8G8B8A8_UNORM : SDL_GPU_TEXTUREFORMAT_R8G8B8A8_UNORM_SRGB;
        info.usage=SDL_GPU_TEXTUREUSAGE_SAMPLER | (mips ? SDL_GPU_TEXTUREUSAGE_COLOR_TARGET : 0);
        info.width=image.width; info.height=image.height; info.layer_count_or_depth=1;
        info.num_levels=mips ? uint32_t(std::floor(std::log2(std::max(image.width,image.height))))+1 : 1;
        info.sample_count=SDL_GPU_SAMPLECOUNT_1;
        auto* texture=SDL_CreateGPUTexture(gpu,&info); require(texture!=nullptr);
        result->textures.push_back(texture);
        result->texels.emplace_back(1.f/image.width,1.f/image.height);
        SDL_GPUTransferBufferCreateInfo upload_info{SDL_GPU_TRANSFERBUFFERUSAGE_UPLOAD,Uint32(image.rgba.size()),0};
        std::unique_ptr<SDL_GPUTransferBuffer,decltype(release_transfer)> upload(SDL_CreateGPUTransferBuffer(gpu,&upload_info),release_transfer);
        require(upload!=nullptr);
        auto* pixels=SDL_MapGPUTransferBuffer(gpu,upload.get(),false); require(pixels!=nullptr);
        std::memcpy(pixels,image.rgba.data(),image.rgba.size()); SDL_UnmapGPUTransferBuffer(gpu,upload.get());
        std::unique_ptr<SDL_GPUCommandBuffer,decltype(cancel)> cmd(SDL_AcquireGPUCommandBuffer(gpu),cancel);
        require(cmd!=nullptr);
        auto* copy_texture=SDL_BeginGPUCopyPass(cmd.get()); require(copy_texture!=nullptr);
        SDL_GPUTextureTransferInfo source{}; source.transfer_buffer=upload.get();
        source.pixels_per_row=image.width; source.rows_per_layer=image.height;
        SDL_GPUTextureRegion region{}; region.texture=texture; region.w=image.width; region.h=image.height; region.d=1;
        SDL_UploadToGPUTexture(copy_texture,&source,&region,false); SDL_EndGPUCopyPass(copy_texture);
        if(info.num_levels>1) SDL_GenerateMipmapsForGPUTexture(cmd.get(),texture);
        require(SDL_SubmitGPUCommandBuffer(cmd.release()));
    }
    for(const auto& material:mesh.materials) {
        auto* sampler=SDL_CreateGPUSampler(gpu,&material.sampler); require(sampler!=nullptr);
        result->samplers.push_back(sampler);
        auto* normal_sampler=SDL_CreateGPUSampler(gpu,&material.sampler); require(normal_sampler!=nullptr);
        result->normal_samplers.push_back(normal_sampler);
    }
    result->parts=mesh.parts; result->materials=mesh.materials;
    if(!mesh.animation) for(auto& part:result->parts) {
        if(part.count<6144) continue;
        constexpr uint32_t stride=3*512;
        for(uint32_t start=part.first;start<part.first+part.count;start+=stride) {
            const auto count=std::min(stride,part.first+part.count-start);
            glm::vec3 lo(std::numeric_limits<float>::max()),hi(std::numeric_limits<float>::lowest());
            for(uint32_t i=start;i<start+count;++i) {
                const auto& v=mesh.vertices[mesh.indices[i]];
                const glm::vec3 p(v.x,v.y,v.z);
                lo=glm::min(lo,p); hi=glm::max(hi,p);
            }
            part.clusters.push_back({start,count,(lo+hi)*.5f,(hi-lo)*.5f});
        }
    }
    result->minimum=mesh.minimum; result->maximum=mesh.maximum;
    result->animation=mesh.animation;
    if(editor_geometry) {
        result->pick_positions.reserve(mesh.vertices.size());
        for(const auto& v:mesh.vertices) result->pick_positions.emplace_back(v.x,v.y,v.z);
        result->pick_indices=mesh.indices;
    }
    if(mesh.animation) { result->vertices=mesh.vertices; result->deformation=mesh.deformation; }
    return result;
}
uint64_t MeshPart::submit(SDL_GPURenderPass* pass,const glm::mat4& clip,glm::vec3 padding,
                          uint32_t instances,uint64_t& calls,bool cull) const {
    if(clusters.empty() || instances!=1 || !cull) {
        SDL_DrawGPUIndexedPrimitives(pass,count,instances,first,0,0);
        ++calls;
        return uint64_t(count/3)*instances;
    }
    const auto r=glm::transpose(clip);
    const glm::vec4 planes[]={r[3]+r[0],r[3]-r[0],r[3]+r[1],r[3]-r[1],r[2],r[3]-r[2]};
    uint32_t begin=0,length=0,total=0;
    auto flush=[&] {
        if(!length) return;
        SDL_DrawGPUIndexedPrimitives(pass,length,1,begin,0,0);
        ++calls; total+=length; length=0;
    };
    for(const auto& cluster:clusters) {
        const auto extent=cluster.extent+padding;
        const auto outside=std::any_of(std::begin(planes),std::end(planes),[&](glm::vec4 p) {
            return glm::dot(p,glm::vec4(cluster.center,1))+glm::dot(glm::abs(glm::vec3(p)),extent)<-.001f;
        });
        if(outside) flush();
        else {
            if(!length) begin=cluster.first;
            length+=cluster.count;
        }
    }
    flush();
    return total/3;
}
void Display::upload(const std::map<std::string,MeshData>& data,const Ctx& ctx) {
    commit_upload(prepare_upload(data)); frame_scene(ctx);
}
std::map<std::string,std::shared_ptr<GpuMesh>> Display::prepare_upload(const std::map<std::string,MeshData>& data) {
    std::map<std::string,std::shared_ptr<GpuMesh>> prepared;
    for(const auto& [key,mesh]:data) prepared.emplace(key,upload_mesh(gpu,mesh,editor_geometry));
    require(SDL_WaitForGPUIdle(gpu));
    return prepared;
}
void Display::commit_upload(std::map<std::string,std::shared_ptr<GpuMesh>>&& prepared) noexcept {
    ray_query.reset(); scene_effects.reset(); reflections.reset();
    shadow_map.reset(); deformations.clear(); meshes.swap(prepared);
    needs_initial_frame=true; auto_frame=true;
}
void Display::frame_scene(const Ctx& ctx,const std::string& entity) {
    auto_frame=entity.empty();
    const auto entities=RenderEntities(ctx);
    Vec3 minimum(std::numeric_limits<double>::max()), maximum(std::numeric_limits<double>::lowest());
    bool any=false;
    for(const auto& instance:entities) {
        if(!entity.empty() && instance.id!=entity) continue;
        const auto& mesh=*meshes.at(instance.mesh);
        auto matrix=instance.matrix;
        for(int corner=0;corner<8;++corner) {
            glm::vec3 local;
            for(int axis=0;axis<3;++axis) local[axis]=float(corner&(1<<axis) ? mesh.maximum[axis] : mesh.minimum[axis]);
            Vec3 world(glm::vec3(matrix*glm::vec4(local,1.f)));
            minimum=glm::min(minimum,world); maximum=glm::max(maximum,world); any=true;
        }
    }
    if(!entity.empty() && HasCamera(ctx,{entity})) {
        if(auto lens=CameraMatrices(ctx,{entity},thumbnail_aspect)) {
            const auto pose=glm::inverse(lens->first);
            const auto origin=Vec3(pose[3]);
            minimum=glm::min(minimum,origin); maximum=glm::max(maximum,origin);
            for(int i=0;i<4;++i) {
                auto corner=Vec3(pose*glm::dvec4((i&1?1.:-1.)/lens->second[0][0],
                                                 (i&2?1.:-1.)/lens->second[1][1],-1,1));
                minimum=glm::min(minimum,corner); maximum=glm::max(maximum,corner);
            }
            any=true;
        }
    }
    if(!any && !entity.empty() && EntityExists(ctx,{entity})) {
        minimum=maximum=Vec3(GetWorldMatrix(ctx,{entity})[3]);
        any=true;
    }
    if(any) {
        needs_initial_frame=false;
        target=(minimum+maximum)*.5;
        int w=960,h=640; SDL_GetWindowSizeInPixels(window,&w,&h);
        const double aspect=double(std::max(w,1))/std::max(h,1);
        const double half_fov=std::atan(std::tan(glm::radians(22.5))*std::min(1.,aspect));
        distance=std::max(1.,glm::length(maximum-minimum)*.5/std::sin(half_fov)*1.15);
    }
}
void Display::screenshot(const std::filesystem::path& path) { capture_path=path; }
void Display::prepare_ui(Ctx& ctx,const std::filesystem::path& root) {
    if(!UiAssets(ctx).empty()) ensure_ui_renderer();
    PrepareUi(ctx,root,ui_renderer.get(),window);
    update_ui(ctx);
}
void Display::ensure_ui_renderer() {
    if(!ui_renderer) ui_renderer=std::make_unique<UiRenderer>(gpu,window,rt::RuntimeDataRoot()/"shaders");
}
void Display::update_ui(Ctx& ctx) {
    int w=0,h=0; SDL_GetWindowSizeInPixels(window,&w,&h);
    UpdateUi(ctx,w,h,SDL_GetWindowDisplayScale(window));
}
void Display::validate_checkpoint_resources(const Ctx& ctx) const {
    for(const auto& mesh:SceneMeshes(ctx))
        if(!meshes.contains(mesh)) throw std::runtime_error("Saved mesh is absent from the loaded GPU resource library");
    for(const auto& asset:SpriteAssets(ctx))
        if(!meshes.contains("@sprite:"+asset.at("id").get<std::string>())) throw std::runtime_error("Saved sprite is absent from the loaded GPU resource library");
    for(const auto& entity:RenderEntities(ctx))
        if(!meshes.contains(entity.mesh)) throw std::runtime_error("Saved entity refers to an unavailable GPU resource");
}
void Display::update_animations(const Ctx& ctx,const std::vector<RenderEntity>& entities) {
    std::set<std::pair<std::string,std::string>> used;
    for(const auto& entity:entities) {
        const auto mesh=meshes.at(entity.mesh); if(!mesh->animation) continue;
        const auto key=std::make_pair(entity.id,entity.mesh); used.insert(key);
        auto vertices=mesh->vertices; auto parts=mesh->parts;
        const auto pose=EntityAnimationPose(ctx,{entity.id},*mesh->animation);
        for(auto& part:parts) {
            glm::vec3 minimum(std::numeric_limits<float>::max()),maximum(std::numeric_limits<float>::lowest());
            for(size_t i=part.first;i<part.first+part.count;++i) {
                const auto& binding=mesh->deformation[i];
                const auto p=part.skin>=0 ? SkinPosition(pose,part.skin,binding.position,{binding.weights.data(),binding.count}) :
                    glm::vec3(pose.nodes.at(part.node)*glm::vec4(binding.position,1));
                vertices[i].x=p.x; vertices[i].y=p.y; vertices[i].z=p.z;
                minimum=glm::min(minimum,p); maximum=glm::max(maximum,p);
            }
            part.center=(minimum+maximum)*.5f;
            for(size_t i=part.first;i<part.first+part.count;i+=3) {
                auto& a=vertices[i]; auto& b=vertices[i+1]; auto& c=vertices[i+2];
                const auto cross=glm::cross(glm::vec3(b.x-a.x,b.y-a.y,b.z-a.z),glm::vec3(c.x-a.x,c.y-a.y,c.z-a.z));
                const auto n=glm::length(cross)>0 ? glm::normalize(cross) : glm::vec3(0,0,1);
                const float shade=.35f+.65f*std::max(0.f,glm::dot(n,glm::normalize(glm::vec3(.3f,.8f,.5f))));
                a.shade=b.shade=c.shade=shade;
                a.nx=b.nx=c.nx=n.x; a.ny=b.ny=c.ny=n.y; a.nz=b.nz=c.nz=n.z;
            }
        }
        const auto bytes=static_cast<Uint32>(vertices.size()*sizeof(Vertex));
        if(!deformations.contains(key)) {
            auto item=std::make_unique<GpuDeformation>(); item->gpu=gpu; item->mesh=mesh;
            SDL_GPUBufferCreateInfo info{SDL_GPU_BUFFERUSAGE_VERTEX,bytes,0};
            item->vertex=SDL_CreateGPUBuffer(gpu,&info); require(item->vertex!=nullptr);
            SDL_GPUTransferBufferCreateInfo transfer{SDL_GPU_TRANSFERBUFFERUSAGE_UPLOAD,bytes,0};
            item->transfer=SDL_CreateGPUTransferBuffer(gpu,&transfer); require(item->transfer!=nullptr);
            deformations.emplace(key,std::move(item));
        }
        auto& item=*deformations.at(key); item.parts=std::move(parts);
        auto* memory=SDL_MapGPUTransferBuffer(gpu,item.transfer,true); require(memory!=nullptr);
        std::memcpy(memory,vertices.data(),bytes); SDL_UnmapGPUTransferBuffer(gpu,item.transfer);
        auto cancel=[](SDL_GPUCommandBuffer* p){SDL_CancelGPUCommandBuffer(p);};
        std::unique_ptr<SDL_GPUCommandBuffer,decltype(cancel)> command(SDL_AcquireGPUCommandBuffer(gpu),cancel);
        require(command!=nullptr); auto* copy=SDL_BeginGPUCopyPass(command.get()); require(copy!=nullptr);
        SDL_GPUTransferBufferLocation source{item.transfer,0}; SDL_GPUBufferRegion destination{item.vertex,0,bytes};
        SDL_UploadToGPUBuffer(copy,&source,&destination,true); SDL_EndGPUCopyPass(copy);
        require(SDL_SubmitGPUCommandBuffer(command.release()));
    }
    std::erase_if(deformations,[&](const auto& item){return !used.contains(item.first);});
}
void Display::render(Ctx& ctx,EntityRef preview,const std::filesystem::path& thumbnail) {
    auto entities=RenderEntities(ctx);
    update_animations(ctx,entities);
    if(auto_frame && needs_initial_frame) frame_scene(ctx);
    auto* command=SDL_AcquireGPUCommandBuffer(gpu); require(command!=nullptr);
    SDL_GPUTexture* swap=nullptr; Uint32 w=0,h=0;
    const bool inspector=!preview.id.empty();
    auto release=[this](SDL_GPUTexture* tex){SDL_ReleaseGPUTexture(gpu,tex);};
    std::unique_ptr<SDL_GPUTexture,decltype(release)> offscreen(nullptr,release);
    if(inspector) {
        w=320; h=std::max(1u,Uint32(std::round(w/thumbnail_aspect)));
        if(!w || !h) { SDL_CancelGPUCommandBuffer(command); return; }
        SDL_GPUTextureCreateInfo info{};
        info.type=SDL_GPU_TEXTURETYPE_2D; info.format=SDL_GetGPUSwapchainTextureFormat(gpu,window);
        info.usage=SDL_GPU_TEXTUREUSAGE_COLOR_TARGET|SDL_GPU_TEXTUREUSAGE_SAMPLER;
        info.width=w; info.height=h; info.num_levels=info.layer_count_or_depth=1;
        info.sample_count=SDL_GPU_SAMPLECOUNT_1;
        offscreen.reset(SDL_CreateGPUTexture(gpu,&info)); swap=offscreen.get(); require(swap!=nullptr);
    } else if(!SDL_WaitAndAcquireGPUSwapchainTexture(command,window,&swap,&w,&h)) {
        SDL_CancelGPUCommandBuffer(command); throw std::runtime_error(SDL_GetError());
    }
    if(!swap || !w || !h) { SDL_SubmitGPUCommandBuffer(command); return; }
    const double scale=play_settings?play_settings->scale:render_scale;
    const Uint32 sw=std::max(1u,Uint32(w*scale)),sh=std::max(1u,Uint32(h*scale));
    const bool timed=gpu_timer && capture_path.empty() && pass_capture_directory.empty() && gpu_timer->begin(command);
    const auto& features=FeatureMetadata(ctx);
    const Json empty=Json::object();
    const auto& three_d=play_settings?play_settings->scene:(features.contains("3d")?features.at("3d"):empty);
    const auto post=three_d.value("post_process",Json::object());
    const auto reflection=three_d.value("reflections",Json::object());
    const auto water=three_d.value("water",Json::object());
    float gust=0;
    const auto wind=three_d.value("wind",Json::object());
    if(auto it=ctx.variables.find(wind.value("gust_variable",std::string{}));it!=ctx.variables.end()) {
        if(auto stamp=std::get_if<double>(&it->second)) {
            const double age=ctx.time-*stamp;
            if(age>=0 && age<4) gust=float(std::sin(age*3.14159/4)*std::exp(-age*.35));
        }
    }
    std::string water_id=water.value("entity",std::string{});
    WaterUniforms water_gpu;
    if(!water_id.empty()) {
        WaterField field(water,ctx.time);
        water_gpu.parameters.x=field.period;
        water_gpu.parameters.z=water.value("ripple_detail",0.f);
        water_gpu.parameters.w=float(ctx.time);
        water_gpu.cells=field.displacement;
        if(gust>0) for(auto& sample:water_gpu.cells) sample*=1+gust*2;
        water_gpu.parameters.y=water_id==reflection.value("entity",std::string{})?1.f:0.f;
    }
    const bool reflect=reflection.value("enabled",true) && !reflection.value("entity",std::string{}).empty();
    const bool changed_reflection=reflect!=bool(reflections);
    if(reflect && !reflections) reflections=std::make_unique<Reflections>(gpu);
    if(!reflect) reflections.reset();
    const bool hdr=post.value("enabled",false);
    auto format=SDL_GetGPUSwapchainTextureFormat(gpu,window);
    auto requested=hdr?SDL_GPU_TEXTUREFORMAT_R16G16B16A16_FLOAT:format;
    const bool changed=scene_format!=requested;
    configure_scene_pipeline(requested);
    const auto effects=three_d.value("effects",Json::array());
    if(changed || effects.empty()) scene_effects.reset();
    if(!scene_effects && !effects.empty()) scene_effects=std::make_unique<SceneEffects>(gpu,scene_format);
    if(changed_reflection || changed || w!=width || h!=height || sw!=scene_width || sh!=scene_height) {
        if(depth) SDL_ReleaseGPUTexture(gpu,depth);
        if(scaled_color) { SDL_ReleaseGPUTexture(gpu,scaled_color); scaled_color=nullptr; }
        SDL_GPUTextureCreateInfo info{};
        info.type=SDL_GPU_TEXTURETYPE_2D; info.format=SDL_GPU_TEXTUREFORMAT_D32_FLOAT;
        info.usage=SDL_GPU_TEXTUREUSAGE_DEPTH_STENCIL_TARGET | SDL_GPU_TEXTUREUSAGE_SAMPLER;
        info.width=sw; info.height=sh; info.layer_count_or_depth=1; info.num_levels=1; info.sample_count=SDL_GPU_SAMPLECOUNT_1;
        depth=SDL_CreateGPUTexture(gpu,&info); require(depth!=nullptr); width=w; height=h;
        scene_width=sw; scene_height=sh;
        if(reflect || hdr || w!=sw || h!=sh) {
            info.format=scene_format;
            info.usage=SDL_GPU_TEXTUREUSAGE_COLOR_TARGET|SDL_GPU_TEXTUREUSAGE_SAMPLER;
            scaled_color=SDL_CreateGPUTexture(gpu,&info); require(scaled_color!=nullptr);
        }
        if(!inspector && auto_frame) frame_scene(ctx);
    }
    draws=triangles=culled=lod_swaps=shadow_triangles=mirror_triangles=0; pick_camera_valid=false;
    SDL_GPUColorTargetInfo color{}; color.texture=scaled_color ? scaled_color : swap;
    // Linear values preserve the existing dark background on the sRGB swapchain.
    color.clear_color={.003333f,.004809f,.007454f,1}; color.load_op=SDL_GPU_LOADOP_CLEAR; color.store_op=SDL_GPU_STOREOP_STORE;
    SDL_GPUDepthStencilTargetInfo depth_info{}; depth_info.texture=depth; depth_info.clear_depth=1.0f;
    depth_info.load_op=SDL_GPU_LOADOP_CLEAR;
    depth_info.store_op=!reflect && !scene_effects && pass_capture_directory.empty()?SDL_GPU_STOREOP_DONT_CARE:SDL_GPU_STOREOP_STORE;
    depth_info.stencil_load_op=SDL_GPU_LOADOP_DONT_CARE; depth_info.stencil_store_op=SDL_GPU_STOREOP_DONT_CARE;
    if(!inspector && !isolated.empty())
        std::erase_if(entities,[&](const auto& e){return !isolated.contains(e.id);});
    if(auto wind=three_d.find("wind");wind!=three_d.end()) {
        const auto tag=wind->value("tag",std::string("wind"));
        for(auto& e:entities) if(HasEntityTag(ctx,{e.id},tag))
            e.wind={wind->value("strength",.08f)*(1+gust*3),float(ctx.time*wind->value("speed",2.4))};
    }
    const bool selected=uses_game_camera(ctx);
    const auto camera=selected ? GameCameraMatrices(ctx,double(w)/h) : std::nullopt;
    glm::mat4 editor_view(1.f),editor_projection(1.f);
    const auto& environment=three_d.value("environment",Json::object());
    glm::vec3 center(target);
    glm::vec3 eye=center+float(distance)*glm::vec3(orbit_back());
    auto view=glm::lookAtRH(eye,center,glm::vec3(0,1,0));
    const float aspect=float(w)/float(h), far_clip=float(distance*30+100);
    const float half=float(distance)*std::tan(glm::radians(22.5f));
    auto projection=flat_view?glm::orthoRH_ZO(-half*aspect,half*aspect,-half,half,-far_clip,far_clip):
                              glm::perspectiveRH_ZO(glm::radians(45.f),aspect,.01f,far_clip);
        if(inspector) {
            if(auto lens=CameraMatrices(ctx,preview,aspect)) {
                view=glm::mat4(lens->first); projection=glm::mat4(lens->second); eye=glm::vec3(glm::inverse(view)[3]);
            }
        } else if(camera) { view=camera->first; projection=camera->second; eye=glm::vec3(glm::inverse(view)[3]); }
    if(auto lod=three_d.find("lod");lod!=three_d.end()) {
        const auto& levels=lod->at("models");
        const float radius=lod->value("radius",25.f);
        const auto& thresholds=lod->contains("screen_pixels")?lod->at("screen_pixels"):empty;
        const float bias=lod->value("pixel_bias",1.f);
        std::map<std::string,std::string> upgrades;
        if(lod->value("enhance_near",false)) {
            for(const auto& [detail,coarse]:levels.items())
                if(!thresholds.contains(detail)) upgrades.emplace(coarse.get<std::string>(),detail);
        }
        for(auto& e:entities) {
            if(meshes.at(e.mesh)->animation) continue;
            const float distance=glm::distance(eye,glm::vec3(e.matrix[3]));
            auto chosen=e.mesh;
            if(auto upgrade=upgrades.find(chosen);upgrade!=upgrades.end() && distance<=radius)
                chosen=upgrade->second;
            else if(levels.contains(chosen) && !thresholds.contains(chosen) && distance>radius)
                chosen=levels.at(chosen).get<std::string>();
            if(auto limit=thresholds.find(chosen);limit!=thresholds.end() && levels.contains(chosen) &&
               meshes.at(chosen)->screen_pixels(projection*view*e.matrix,glm::vec2(sw,sh))<limit->get<float>()*bias)
                chosen=levels.at(chosen).get<std::string>();
            auto model=meshes.find(chosen);
            if(chosen!=e.mesh && model!=meshes.end() && !model->second->animation) {
                e.mesh=chosen;
                ++lod_swaps;
            }
        }
    }
    ShadowUniforms shadows;
    auto lighting=three_d.value("lights",Json::array());
    const auto air=SceneAtmosphere(three_d.value("atmosphere",Json::object()),ctx);
    const bool has_air=air.sun.w>0;
    if(has_air) {
        auto sun=std::find_if(lighting.begin(),lighting.end(),[](const Json& l){return l.value("kind","")=="directional";});
        if(sun==lighting.end()) sun=lighting.insert(lighting.begin(),Json{{"kind","directional"}});
        (*sun)["direction"]={air.direction.x,air.direction.y,air.direction.z};
        (*sun)["color"]={air.sun.x,air.sun.y,air.sun.z};
        (*sun)["intensity"]=air.sun.w;
    }
    const auto settings=three_d.value("shadows",Json::object());
    for(size_t i=0;i<std::min<size_t>(4,lighting.size());++i) {
        const auto& light=lighting[i];
        const auto kind=light.value("kind",std::string("point"));
        const auto v=light.value("direction",Json::array({.3,.8,.5}));
        glm::vec3 dir{v[0].get<float>(),v[1].get<float>(),v[2].get<float>()};
        if(glm::length(dir)<.0001f) continue;
        dir=glm::normalize(dir);
        if(kind=="spot") shadows.cones[i]=glm::vec4(dir,std::cos(glm::radians(light.value("angle",30.f))));
        if(kind=="directional" && light.value("casts_shadow",false) && shadows.settings.x<0) {
            const int side=settings.value("resolution",512);
            if(!shadow_map || shadow_map->side!=side) shadow_map=std::make_unique<ShadowMap>(gpu,side);
            shadows.splits.w=settings.value("soft_filter",false)?1.f:0.f;
            shadows.settings={float(i),0,settings.value("bias",.0006f),float(settings.value("debug",0))};
            shadow_map->render(*this,command,entities,view,projection,dir,settings.value("distance",40.f),shadows,ctx.time,settings.value("refresh_hz",0));
        }
    }
    auto* pass=SDL_BeginGPURenderPass(command,&color,1,&depth_info); require(pass!=nullptr);
    if((has_air || !entities.empty() || !environment.empty() || (gizmo && gizmo->active())) && (!selected || camera)) {
        inverse_view_projection=glm::inverse(projection*view); pick_camera_valid=true;
        editor_view=view; editor_projection=projection;
        // Up to four directional/point lights are uploaded to the compact mesh
        // material UBO. Clustered-light authoring remains a later scale-up.
        glm::vec4 pbr(-1.f,1.f,0.f,0.f), scene_emission(0.f);
        glm::vec4 light_direction_intensity[4]={{.3f,.8f,.5f,1.f},{0,0,0,0},{0,0,0,0},{0,0,0,0}};
        glm::vec4 light_color_kind[4]={{1.f,1.f,1.f,0.f},{0,0,0,0},{0,0,0,0},{0,0,0,0}};
        std::string feature_normal_map;
        const GpuMesh* probe=nullptr;
        glm::vec4 environment_settings(0.f);
        if(auto it=meshes.find("@environment:"+environment.value("atlas",std::string{}));it!=meshes.end()) {
            probe=it->second.get();
            environment_settings={environment.at("scale").get<float>()*environment.value("intensity",1.f),
                                  probe->texels[0].y*7.f,0,0};
            pbr={0.f,.5f,1.f,0.f};
        }
        if(three_d.is_object()) {
            if(three_d.contains("pbr") && three_d.at("pbr").is_object()) {
                const auto& value=three_d.at("pbr");
                pbr.x=float(value.value("metallic",0.0)); pbr.y=float(value.value("roughness",.5)); pbr.z=1.f;
                feature_normal_map=value.value("normal_map",std::string());
                if(value.contains("emission") && value.at("emission").is_array() && value.at("emission").size()==3)
                    scene_emission=glm::vec4(value.at("emission")[0],value.at("emission")[1],value.at("emission")[2],0.f);
            }
            if(!lighting.empty()) {
                const auto& lights=lighting;
                const auto count=std::min<std::size_t>(4,lights.size());
                for(std::size_t light=0;light<count;++light) {
                    const auto& value=lights.at(light); if(!value.is_object()) continue;
                    const auto color=value.value("color",Json::array({1.,1.,1.}));
                    if(!color.is_array()||color.size()!=3) continue;
                    light_color_kind[light]={float(color[0]),float(color[1]),float(color[2]),0.f};
                    light_direction_intensity[light].w=float(value.value("intensity",1.0));
                    if(has_air && light!=0 && value.value("kind","")=="directional")
                        light_direction_intensity[light].w*=air.zenith.w;
                    const auto kind=value.value("kind",std::string("directional"));
                    if(kind!="directional" && value.contains("position") && value.at("position").is_array() && value.at("position").size()==3) {
                        const auto& position=value.at("position");
                        light_direction_intensity[light].x=float(position[0]); light_direction_intensity[light].y=float(position[1]); light_direction_intensity[light].z=float(position[2]);
                        light_color_kind[light].w=1.f;
                    } else if(value.contains("direction") && value.at("direction").is_array() && value.at("direction").size()==3) {
                        const auto& direction=value.at("direction");
                        light_direction_intensity[light].x=float(direction[0]); light_direction_intensity[light].y=float(direction[1]); light_direction_intensity[light].z=float(direction[2]);
                    }
                }
            }
        }
        if(!lighting.empty()) pbr.z=1.f;
        SDL_PushGPUFragmentUniformData(command,2,&shadows,sizeof(shadows));
        const GpuMesh* feature_normal=nullptr;
        if(!feature_normal_map.empty()) {
            if(auto found=meshes.find("@pbr_normal:"+feature_normal_map); found!=meshes.end()) feature_normal=found->second.get();
        }
        struct Draw { const RenderEntity* instance; const GpuMesh* mesh; const MeshPart* part; SDL_GPUBuffer* vertex; float z; };
        std::vector<Draw> opaque,transparent;
        for(const auto& instance:entities) {
            const auto& mesh=*meshes.at(instance.mesh);
            if(instance.id!=water_id && mesh.outside_view(projection*view*instance.matrix,mesh.wind_padding(instance.wind.x))) {
                ++culled;
                continue;
            }
            const auto* deformation=mesh.animation ? deformations.at({instance.id,instance.mesh}).get() : nullptr;
            for(const auto& part:deformation ? deformation->parts : mesh.parts) {
                const float z=(view*instance.matrix*glm::vec4(part.center,1.f)).z;
                const bool blend=instance.material ? instance.material->alpha_mode=="blend" : mesh.materials[part.material].alpha_mode==2;
                auto& list=blend ? transparent : opaque;
                list.push_back({&instance,&mesh,&part,deformation ? deformation->vertex : mesh.vertex,z});
            }
        }
        // shortcut: sort transparent primitives by center; intersecting transparent
        // triangles need order-independent transparency when that renderer arrives.
        auto order=[](const auto& a,const auto& b) {
            if(a.instance->sorting_layer!=b.instance->sorting_layer) return a.instance->sorting_layer<b.instance->sorting_layer;
            if(a.instance->sorting_order!=b.instance->sorting_order) return a.instance->sorting_order<b.instance->sorting_order;
            return a.z<b.z;
        };
        if(three_d.contains("lod") && three_d.at("lod").value("front_to_back",false) &&
           std::none_of(opaque.begin(),opaque.end(),[](const auto& d){return d.instance->sprite;})) {
            std::stable_sort(opaque.begin(),opaque.end(),[&](const auto& a,const auto& b) {
                if(a.instance->sorting_layer==b.instance->sorting_layer && a.instance->sorting_order==b.instance->sorting_order)
                    return a.z>b.z;
                return order(a,b);
            });
        } else std::stable_sort(opaque.begin(),opaque.end(),order);
        std::stable_sort(transparent.begin(),transparent.end(),order);
        struct SurfaceUniforms { glm::ivec4 header{0}; glm::vec4 data[48]{}; } surface;
        if(auto p=three_d.find("surface_program");p!=three_d.end()) {
            const auto& ops=p->at("instructions");
            if(!ops.is_array() || ops.empty() || ops.size()>24) throw std::runtime_error("Invalid surface program length");
            surface.header={int(ops.size()),p->at("output").get<int>(),0,0};
            if(surface.header.y<0 || surface.header.y>=surface.header.x) throw std::runtime_error("Invalid surface output");
            for(size_t i=0;i<ops.size();++i) {
                const auto& op=ops[i].at(0);
                const int code=op.at(0).get<int>();
                if(code<0 || code>8) throw std::runtime_error("Unknown surface operation");
                for(int j=1;j<=2;++j) {
                    int r=op.at(j).get<int>();
                    if(r<0 || r>=int(std::max<size_t>(1,i))) throw std::runtime_error("Invalid surface register");
                }
                for(int j=0;j<4;++j) {
                    surface.data[2*i][j]=op.at(j).get<float>();
                    surface.data[2*i+1][j]=ops[i].at(1).at(j).get<float>();
                }
            }
        }
        SDL_PushGPUFragmentUniformData(command,1,&surface,sizeof(glm::ivec4)+surface.header.x*2*sizeof(glm::vec4));
        SDL_PushGPUVertexUniformData(command,1,&water_gpu,water_id.empty()?sizeof(glm::vec4):sizeof(water_gpu));
        constexpr size_t batch_limit=64; // Matches the model array in Mesh.vert.hlsl.
        auto draw=[&](const Draw* batch,size_t count) {
            const auto& item=batch[0];
            const auto& instance=*item.instance; const auto& mesh=*item.mesh; const auto& part=*item.part;
            struct Transforms { glm::mat4 vp; glm::vec4 uv, waves; glm::mat4 models[batch_limit]; };
            Transforms transform;
            transform.vp=projection*view;
            const bool is_water=instance.id==water_id;
            transform.uv=instance.uv;
            transform.waves=glm::vec4(is_water?1.f:0.f,instance.wind.x,instance.wind.y,0);
            for(size_t i=0;i<count;++i) transform.models[i]=batch[i].instance->matrix;
            SDL_PushGPUVertexUniformData(command,0,&transform,Uint32(offsetof(Transforms,models)+count*sizeof(glm::mat4)));
            const auto& material=mesh.materials[part.material];
            glm::vec4 parameters[19]={{float(material.alpha_mode),material.alpha_cutoff,material.unlit ? 1.f : 0.f,0},material.base_color,{},pbr,
                scene_emission+glm::vec4(material.emission,0.f),light_direction_intensity[0],light_direction_intensity[1],light_direction_intensity[2],light_direction_intensity[3],
                light_color_kind[0],light_color_kind[1],light_color_kind[2],light_color_kind[3],glm::vec4(eye,1.f)};
            if(pbr.z!=0 && pbr.x<0) {
                parameters[3].x=material.metallic;
                parameters[3].y=material.roughness;
            }
            if(pbr.z!=0 && (material.normal_image!=std::numeric_limits<std::size_t>::max() || feature_normal)) parameters[3].w=material.normal_image==std::numeric_limits<std::size_t>::max() ? 1.f : material.normal_scale;
            if(instance.material) {
                const auto& value=*instance.material;
                const float mode=value.alpha_mode=="blend" ? 2.f : value.alpha_mode=="mask" ? 1.f : 0.f;
                parameters[0]={mode,float(value.alpha_cutoff),value.unlit ? 1.f : 0.f,0};
                parameters[1]=glm::vec4(glm::vec3(value.color),float(value.opacity));
            }
            if(instance.sprite) {
                parameters[0].w=1;
                const auto start=glm::vec2(instance.uv.z,instance.uv.w);
                const auto end=start+glm::vec2(instance.uv.x,instance.uv.y);
                const auto half=mesh.texels[material.image]*.5f;
                parameters[2]=glm::vec4(glm::min(start,end)+half,glm::max(start,end)-half);
            }
            parameters[16]=air.horizon; parameters[17]=air.zenith; parameters[18]=air.sun;
            parameters[14]=environment_settings;
            parameters[14].w=(is_water && reflect && water_gpu.parameters.y>0 && reflection.value("water_fresnel",false))?1.f:0.f;
            parameters[15]={is_water?1.f+water.value("bed_depth_range",0.f):0.f,water.value("foam",.7f),water_gpu.parameters.z,water_gpu.parameters.w};
            SDL_PushGPUFragmentUniformData(command,0,parameters,sizeof(parameters));
            const auto normal_image=material.normal_image==std::numeric_limits<std::size_t>::max() ? material.image : material.normal_image;
            SDL_GPUTextureSamplerBinding textures[4]={{mesh.textures[material.image],mesh.samplers[part.material]},
                {feature_normal ? feature_normal->textures[0] : mesh.textures[normal_image],
                 feature_normal ? feature_normal->samplers[0] : mesh.normal_samplers[part.material]},
                {probe ? probe->textures[0] : mesh.textures[material.image],probe ? probe->samplers[0] : mesh.samplers[part.material]},
                {shadows.settings.x>=0?shadow_map->atlas:mesh.textures[material.image],
                 shadows.settings.x>=0?shadow_map->sampler:mesh.samplers[part.material]}};
            SDL_BindGPUFragmentSamplers(pass,0,textures,4);
            SDL_GPUBufferBinding vb{item.vertex,0}, ib{mesh.index,0};
            SDL_BindGPUVertexBuffers(pass,0,&vb,1); SDL_BindGPUIndexBuffer(pass,&ib,SDL_GPU_INDEXELEMENTSIZE_32BIT);
            triangles+=part.submit(pass,transform.vp*instance.matrix,mesh.wind_padding(instance.wind.x),Uint32(count),draws,!is_water);
        };
        // Only coalesce adjacent opaque draws. Layer order and alpha blending retain
        // their established semantics, including coplanar meshes and sorted sprites.
        auto compatible=[&](const Draw& a,const Draw& b) {
            const auto &x=*a.instance, &y=*b.instance;
            return x.id!=water_id && y.id!=water_id && a.part==b.part && a.vertex==b.vertex && x.material==y.material &&
                   x.wind==y.wind && x.sprite==y.sprite && x.uv==y.uv && x.sorting_layer==y.sorting_layer &&
                   x.sorting_order==y.sorting_order;
        };
        SDL_BindGPUGraphicsPipeline(pass,pipeline);
        for(size_t i=0;i<opaque.size();) {
            size_t count=1;
            while(count<batch_limit && i+count<opaque.size() && compatible(opaque[i],opaque[i+count])) ++count;
            draw(&opaque[i],count);
            i+=count;
        }
        if((probe || has_air) && environment.value("visible",true)) {
                if(analytic_sky!=has_air && sky_pipeline) {
                    SDL_ReleaseGPUGraphicsPipeline(gpu,sky_pipeline); sky_pipeline=nullptr;
                }
                analytic_sky=has_air;
                if(!sky_pipeline) {
                    auto* vs=LoadDisplayShader(gpu,"Sky.vert.spv",SDL_GPU_SHADERSTAGE_VERTEX,0);
                    auto* fs=LoadDisplayShader(gpu,has_air?"Atmosphere.frag.spv":"Sky.frag.spv",SDL_GPU_SHADERSTAGE_FRAGMENT,1,has_air?0:1);
                    SDL_GPUColorTargetDescription target_desc{};
                    target_desc.format=scene_format;
                    SDL_GPUGraphicsPipelineCreateInfo info{};
                    info.vertex_shader=vs; info.fragment_shader=fs; info.primitive_type=SDL_GPU_PRIMITIVETYPE_TRIANGLELIST;
                    info.depth_stencil_state.enable_depth_test=true;
                    info.depth_stencil_state.compare_op=SDL_GPU_COMPAREOP_LESS_OR_EQUAL;
                    info.rasterizer_state.fill_mode=SDL_GPU_FILLMODE_FILL;
                    info.rasterizer_state.cull_mode=SDL_GPU_CULLMODE_NONE;
                    info.target_info.num_color_targets=1; info.target_info.color_target_descriptions=&target_desc;
                    info.target_info.has_depth_stencil_target=true; info.target_info.depth_stencil_format=SDL_GPU_TEXTUREFORMAT_D32_FLOAT;
                    sky_pipeline=SDL_CreateGPUGraphicsPipeline(gpu,&info);
                    SDL_ReleaseGPUShader(gpu,vs); SDL_ReleaseGPUShader(gpu,fs); require(sky_pipeline!=nullptr);
                }
                struct Sky { glm::mat4 inverse; glm::vec4 settings; Atmosphere air; } sky{inverse_view_projection,environment_settings,air};
                sky.settings.z=float(ctx.time);
                SDL_PushGPUFragmentUniformData(command,0,&sky,sizeof(sky));

                SDL_BindGPUGraphicsPipeline(pass,sky_pipeline);
                if(!has_air) {
                    SDL_GPUTextureSamplerBinding sky_texture{probe->textures[0],probe->samplers[0]};
                    SDL_BindGPUFragmentSamplers(pass,0,&sky_texture,1);
                }
                SDL_DrawGPUPrimitives(pass,3,1,0,0);
        }
        if(!inspector && gizmo && gizmo->shows_grid()) {
            if(!grid_pipeline) {
                auto* vert=LoadDisplayShader(gpu,"EditorGrid.vert.spv",SDL_GPU_SHADERSTAGE_VERTEX,1);
                auto* frag=LoadDisplayShader(gpu,"EditorGrid.frag.spv",SDL_GPU_SHADERSTAGE_FRAGMENT,0);
                SDL_GPUColorTargetDescription target_desc{};
                target_desc.format=scene_format;
                auto& blend=target_desc.blend_state;
                blend.enable_blend=true;
                blend.src_color_blendfactor=SDL_GPU_BLENDFACTOR_SRC_ALPHA;
                blend.dst_color_blendfactor=SDL_GPU_BLENDFACTOR_ONE_MINUS_SRC_ALPHA;
                blend.src_alpha_blendfactor=SDL_GPU_BLENDFACTOR_ONE;
                blend.dst_alpha_blendfactor=SDL_GPU_BLENDFACTOR_ONE_MINUS_SRC_ALPHA;
                blend.color_blend_op=blend.alpha_blend_op=SDL_GPU_BLENDOP_ADD;
                SDL_GPUGraphicsPipelineCreateInfo info{};
                info.vertex_shader=vert; info.fragment_shader=frag;
                info.primitive_type=SDL_GPU_PRIMITIVETYPE_LINELIST;
                info.depth_stencil_state.enable_depth_test=true;
                info.depth_stencil_state.compare_op=SDL_GPU_COMPAREOP_LESS_OR_EQUAL;
                info.target_info.has_depth_stencil_target=true;
                info.target_info.depth_stencil_format=SDL_GPU_TEXTUREFORMAT_D32_FLOAT;
                info.target_info.color_target_descriptions=&target_desc; info.target_info.num_color_targets=1;
                grid_pipeline=SDL_CreateGPUGraphicsPipeline(gpu,&info);
                SDL_ReleaseGPUShader(gpu,vert); SDL_ReleaseGPUShader(gpu,frag); require(grid_pipeline!=nullptr);
            }
            const float step=gizmo->spacing();
            struct {glm::mat4 vp; glm::vec4 settings;} grid{projection*view,
                {float(std::floor(target.x/step)*step),float(std::floor(target.z/step)*step),step,40.f}};
            SDL_BindGPUGraphicsPipeline(pass,grid_pipeline);
            SDL_PushGPUVertexUniformData(command,0,&grid,sizeof(grid));
            SDL_DrawGPUPrimitives(pass,324,1,0,0);
        }
        SDL_BindGPUGraphicsPipeline(pass,blend_pipeline);
        for(const auto& item:transparent) draw(&item,1);
    }
    SDL_EndGPURenderPass(pass);
    if(scene_effects) scene_effects->render(*this,command,color.texture,effects,ctx,view,projection);
    if(timed) gpu_timer->mark(command,1);
    FrameCapture readback(gpu);
    auto pixel_format=(format==SDL_GPU_TEXTUREFORMAT_B8G8R8A8_UNORM || format==SDL_GPU_TEXTUREFORMAT_B8G8R8A8_UNORM_SRGB)
                      ? SDL_PIXELFORMAT_BGRA32 : SDL_PIXELFORMAT_RGBA32;
    if(!pass_capture_directory.empty()) {
        readback.read(command,color.texture,sw,sh,hdr ? SDL_PIXELFORMAT_RGBA64_FLOAT : pixel_format,pass_capture_directory/"scene.bmp");
        readback.read(command,depth,sw,sh,SDL_PIXELFORMAT_UNKNOWN,pass_capture_directory/"depth.f32");
    }
    auto* scene_result=color.texture;
    if(reflections) scene_result=reflections->render(*this,command,color.texture,reflection,environment,air,water_gpu,entities,view,projection,ctx.time);
    if(hdr) {
        if(!post_pipeline) {
            auto* vert=LoadDisplayShader(gpu,"UiComposite.vert.spv",SDL_GPU_SHADERSTAGE_VERTEX,0);
            auto* frag=LoadDisplayShader(gpu,"Post.frag.spv",SDL_GPU_SHADERSTAGE_FRAGMENT,1,1);
            SDL_GPUColorTargetDescription target_info{}; target_info.format=format;
            SDL_GPUGraphicsPipelineCreateInfo info{};
            info.vertex_shader=vert; info.fragment_shader=frag;
            info.primitive_type=SDL_GPU_PRIMITIVETYPE_TRIANGLELIST;
            info.target_info.num_color_targets=1; info.target_info.color_target_descriptions=&target_info;
            post_pipeline=SDL_CreateGPUGraphicsPipeline(gpu,&info);
            SDL_ReleaseGPUShader(gpu,vert); SDL_ReleaseGPUShader(gpu,frag);
            require(post_pipeline!=nullptr);
            SDL_GPUSamplerCreateInfo sampling{};
            sampling.min_filter=sampling.mag_filter=SDL_GPU_FILTER_LINEAR;
            sampling.address_mode_u=sampling.address_mode_v=sampling.address_mode_w=SDL_GPU_SAMPLERADDRESSMODE_CLAMP_TO_EDGE;
            post_sampler=SDL_CreateGPUSampler(gpu,&sampling); require(post_sampler!=nullptr);
        }
        SDL_GPUColorTargetInfo destination{}; destination.texture=swap;
        destination.load_op=SDL_GPU_LOADOP_DONT_CARE; destination.store_op=SDL_GPU_STOREOP_STORE;
        auto* composite=SDL_BeginGPURenderPass(command,&destination,1,nullptr); require(composite!=nullptr);
        const glm::vec4 uniforms[]={{std::exp2(post.value("exposure",0.f)),post.value("bloom",.2f),
            post.value("threshold",1.f),post.value("saturation",1.f)},
            {1.f/sw,1.f/sh,post.value("fxaa",true)?1.f:0.f,post.value("contrast",1.f)}};
        SDL_GPUTextureSamplerBinding input{scene_result,post_sampler};
        SDL_BindGPUGraphicsPipeline(composite,post_pipeline);
        SDL_BindGPUFragmentSamplers(composite,0,&input,1);
        SDL_PushGPUFragmentUniformData(command,0,uniforms,sizeof(uniforms));
        SDL_DrawGPUPrimitives(composite,3,1,0,0);
        SDL_EndGPURenderPass(composite);
    } else if(scaled_color) {
        SDL_GPUBlitInfo blit{};
        blit.source.texture=scene_result; blit.source.w=sw; blit.source.h=sh;
        blit.destination.texture=swap; blit.destination.w=w; blit.destination.h=h;
        blit.load_op=SDL_GPU_LOADOP_DONT_CARE; blit.filter=SDL_GPU_FILTER_LINEAR;
        SDL_BlitGPUTexture(command,&blit);
    }
    const bool has_ui=ui_renderer && !UiAssets(ctx).empty();
    if(timed) gpu_timer->mark(command,2);
    if(has_ui) {
        UpdateUi(ctx,w,h,SDL_GetWindowDisplayScale(window));
        ui_renderer->begin(command,swap,w,h);
        RenderUi(ctx);
        ui_renderer->end();
    }
    if(!inspector && play_settings && play_settings->open) play_settings->render(ctx,command,swap);
    if(!inspector && gizmo && gizmo->active() && pick_camera_valid)
        gizmo->render(ctx,command,swap,editor_view,editor_projection);
    // Reflection history stores depth in alpha; presented window captures are opaque.
    const auto output_format=pixel_format==SDL_PIXELFORMAT_BGRA32?SDL_PIXELFORMAT_BGRX32:SDL_PIXELFORMAT_RGBX32;
    if(!pass_capture_directory.empty())
        readback.read(command,swap,w,h,output_format,pass_capture_directory/"output.bmp");
    if(inspector) readback.read(command,swap,w,h,output_format,thumbnail);
    if(!capture_path.empty()) readback.read(command,swap,w,h,output_format,capture_path);
    if(timed) { gpu_timer->mark(command,3); gpu_timer->submit(command); }
    else readback.submit(command);
    if(!capture_path.empty()) { completed_capture=capture_path; capture_path.clear(); }
    if(!pass_capture_directory.empty()) {
        completed_passes={{"event","frame_passes"},{"frame",ctx.frame},{"scaled",sw!=w || sh!=h},{"hdr",hdr},{"ui",has_ui},
                          {"draws",draws},{"triangles",triangles},{"scene_width",sw},{"scene_height",sh}};
        pass_capture_directory.clear();
    }
}
}
