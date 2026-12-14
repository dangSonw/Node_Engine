#include "app_paths.hpp"
#include "display.hpp"
#include "water.hpp"
#include "atmosphere.hpp"
#include "weather.hpp"
#include "frame_capture.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <glm/gtc/type_ptr.hpp>
#include <cstring>
#include <fstream>
#include <limits>
#include <utility>

namespace rt {
static void require(bool okay) { if(!okay) throw std::runtime_error(SDL_GetError()); }
SDL_GPUShader* LoadDisplayShader(SDL_GPUDevice* gpu, const char* filename, SDL_GPUShaderStage stage,
                                 uint32_t uniforms, uint32_t samplers, uint32_t storage_buffers) {
    std::filesystem::path path=rt::RuntimeDataRoot()/"shaders"/filename;
    auto encoded=path.u8string();
    size_t length=0; void* bytes=SDL_LoadFile(reinterpret_cast<const char*>(encoded.c_str()),&length);
    if(!bytes) throw std::runtime_error("Cannot read shader: "+path.string());
    SDL_GPUShaderCreateInfo info{};
    info.code_size=length; info.code=static_cast<Uint8*>(bytes); info.entrypoint="main";
    info.format=SDL_GPU_SHADERFORMAT_SPIRV; info.stage=stage; info.num_uniform_buffers=uniforms;
    info.num_samplers=samplers;
    info.num_storage_buffers=storage_buffers;
    auto* result=SDL_CreateGPUShader(gpu,&info); SDL_free(bytes); require(result!=nullptr); return result;
}
Display::Display() {
    require(SDL_Init(SDL_INIT_VIDEO | SDL_INIT_EVENTS));
    window=SDL_CreateWindow("Node_Engine - Game View",960,640,SDL_WINDOW_RESIZABLE | SDL_WINDOW_HIGH_PIXEL_DENSITY);
    require(window!=nullptr);
    gpu=SDL_CreateGPUDevice(SDL_GPU_SHADERFORMAT_SPIRV,false,nullptr); require(gpu!=nullptr);
    require(SDL_ClaimWindowForGPUDevice(gpu,window));
    require(SDL_SetGPUSwapchainParameters(gpu,window,SDL_GPU_SWAPCHAINCOMPOSITION_SDR_LINEAR,SDL_GPU_PRESENTMODE_VSYNC));
}
enum class MeshVariant { Indexed, Motion, Skin, SkinMotion };
static SDL_GPUGraphicsPipeline* mesh_pipeline(SDL_GPUDevice* gpu,SDL_GPUTextureFormat format,
                                              MeshVariant variant,bool basic,SDL_GPUGraphicsPipeline** blended=nullptr) {
    const bool motion=variant==MeshVariant::Motion || variant==MeshVariant::SkinMotion;
    const bool skin=variant==MeshVariant::Skin || variant==MeshVariant::SkinMotion;
    auto release=[gpu](SDL_GPUShader* s){SDL_ReleaseGPUShader(gpu,s);};
    using Shader=std::unique_ptr<SDL_GPUShader,decltype(release)>;
    const auto* vertex=motion?"Motion.vert.spv":"Mesh.vert.spv";
    if(skin) vertex=motion?"SkinMotion.vert.spv":"SkinBatch.vert.spv";
    Shader vs(LoadDisplayShader(gpu,vertex,SDL_GPU_SHADERSTAGE_VERTEX,2+motion+skin,0,skin?1:0),release);
    const auto* fragment=motion?"Motion.frag.spv":"Mesh.frag.spv";
    if(basic) fragment=motion?"BasicMotion.frag.spv":"Basic.frag.spv";
    Shader fs(LoadDisplayShader(gpu,fragment,SDL_GPU_SHADERSTAGE_FRAGMENT,basic?1:3,basic?1:6),release);
    SDL_GPUVertexBufferDescription vb{}; vb.slot=0; vb.pitch=sizeof(Vertex); vb.input_rate=SDL_GPU_VERTEXINPUTRATE_VERTEX;
    SDL_GPUVertexAttribute attrs[5]{};
    attrs[0].location=0; attrs[0].buffer_slot=0; attrs[0].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT3; attrs[0].offset=0;
    attrs[1].location=1; attrs[1].buffer_slot=0; attrs[1].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT4; attrs[1].offset=12;
    attrs[2].location=2; attrs[2].buffer_slot=0; attrs[2].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT2; attrs[2].offset=28;
    attrs[3].location=3; attrs[3].buffer_slot=0; attrs[3].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT; attrs[3].offset=36;
    attrs[4].location=4; attrs[4].buffer_slot=0; attrs[4].format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT3; attrs[4].offset=40;
    SDL_GPUColorTargetDescription targets[2]{};
    targets[0].format=targets[1].format=format;
    SDL_GPUGraphicsPipelineCreateInfo info{};
    info.vertex_shader=vs.get(); info.fragment_shader=fs.get();
    if(!skin) info.vertex_input_state={&vb,1,attrs,5};
    info.primitive_type=SDL_GPU_PRIMITIVETYPE_TRIANGLELIST;
    info.rasterizer_state.fill_mode=SDL_GPU_FILLMODE_FILL;
    info.rasterizer_state.cull_mode=SDL_GPU_CULLMODE_NONE;
    info.multisample_state.sample_count=SDL_GPU_SAMPLECOUNT_1;
    info.depth_stencil_state.enable_depth_test=true; info.depth_stencil_state.enable_depth_write=true;
    info.depth_stencil_state.compare_op=SDL_GPU_COMPAREOP_LESS_OR_EQUAL;
    info.target_info.color_target_descriptions=targets; info.target_info.num_color_targets=motion?2:1;
    info.target_info.has_depth_stencil_target=true; info.target_info.depth_stencil_format=SDL_GPU_TEXTUREFORMAT_D32_FLOAT;
    auto* opaque=SDL_CreateGPUGraphicsPipeline(gpu,&info);
    require(opaque!=nullptr);
    if(!blended) return opaque;
    info.depth_stencil_state.enable_depth_write=false;
    auto& blend=targets[0].blend_state;
    blend.enable_blend=true;
    blend.src_color_blendfactor=SDL_GPU_BLENDFACTOR_SRC_ALPHA;
    blend.dst_color_blendfactor=SDL_GPU_BLENDFACTOR_ONE_MINUS_SRC_ALPHA;
    blend.color_blend_op=SDL_GPU_BLENDOP_ADD;
    blend.src_alpha_blendfactor=SDL_GPU_BLENDFACTOR_ONE;
    blend.dst_alpha_blendfactor=SDL_GPU_BLENDFACTOR_ONE_MINUS_SRC_ALPHA;
    blend.alpha_blend_op=SDL_GPU_BLENDOP_ADD;
    *blended=SDL_CreateGPUGraphicsPipeline(gpu,&info);
    if(!*blended) SDL_ReleaseGPUGraphicsPipeline(gpu,opaque);
    require(*blended!=nullptr);
    return opaque;
}
void Display::MeshPipelines::release(SDL_GPUDevice* gpu) {
    for(auto* pipeline:{opaque,blended,motion,skin,skin_motion})
        if(pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,pipeline);
    *this=MeshPipelines{basic};
}
void Display::configure_scene_pipeline(SDL_GPUTextureFormat format) {
    if(scene_format==format) return;
    standard.release(gpu);
    basic.release(gpu);
    basic_failed=basic_motion_failed=false;
    for(auto slot:{&sky_pipeline,&grid_pipeline}) {
        if(*slot) SDL_ReleaseGPUGraphicsPipeline(gpu,*slot);
        *slot=nullptr;
    }
    scene_format=format;
}
Display::MeshPipelines& Display::scene_pipelines(bool simple,bool motion) {
    // A scene can switch lighting or weather while playing. Keep both sets
    // once used and compile only the variants required by this render target.
    auto prepare=[&](MeshPipelines& set) {
        if(!set.opaque) set.opaque=mesh_pipeline(gpu,scene_format,MeshVariant::Indexed,set.basic,&set.blended);
        if(motion && !set.motion) set.motion=mesh_pipeline(gpu,scene_format,MeshVariant::Motion,set.basic);
    };
    if(simple && !basic_failed && !(motion && basic_motion_failed)) {
        try {
            prepare(basic);
            return basic;
        } catch(const std::runtime_error& error) {
            // A missing motion shader still permits the basic path without TAA.
            if(basic.opaque) basic_motion_failed=true;
            else basic_failed=true;
            SDL_Log("Using standard material shaders: %s",error.what());
        }
    }
    prepare(standard);
    return standard;
}
SDL_GPUGraphicsPipeline* Display::skin_draw_pipeline(MeshPipelines& set,bool motion) {
    auto*& result=motion?set.skin_motion:set.skin;
    auto& failed=motion?set.skin_motion_failed:set.skin_failed;
    if(!result && !failed) {
        try {
            result=mesh_pipeline(gpu,scene_format,motion?MeshVariant::SkinMotion:MeshVariant::Skin,set.basic);
        } catch(const std::runtime_error& error) {
            failed=true;
            SDL_Log("Using indexed animation draws: %s",error.what());
        }
    }
    return result;
}
Display::~Display() {
    image_decoders.reset();
    if(gpu) {
        SDL_WaitForGPUIdle(gpu);
        temporal.reset();
        scene_effects.reset();
        reflections.reset();
        shelter.reset();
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
        deformations.clear(); meshes.clear(); spare_meshes.clear(); staged_meshes.clear();
        for(auto* pipeline:{rigid_skin.pipeline,weighted_skin.pipeline,storage_skin.pipeline})
            if(pipeline) SDL_ReleaseGPUComputePipeline(gpu,pipeline);
        standard.release(gpu);
        basic.release(gpu);
        if(grid_pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,grid_pipeline);
        if(sky_pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,sky_pipeline);
        if(window) SDL_ReleaseWindowFromGPUDevice(gpu,window);
        SDL_DestroyGPUDevice(gpu);
    }
    if(window) SDL_DestroyWindow(window);
    SDL_Quit();
}
static uint32_t image_levels(const MeshData& mesh,size_t i) {
    const bool mips=std::any_of(mesh.materials.begin(),mesh.materials.end(),[&](const auto& m) {
        return (m.image==i || m.normal_image==i) && m.mipmaps;
    });
    const auto& image=mesh.images[i];
    return mips ? uint32_t(std::floor(std::log2(std::max(image.width,image.height))))+1 : 1;
}
static uint64_t image_bytes(const ImageData& image,uint32_t levels) {
    uint64_t bytes=0;
    for(uint32_t level=0;level<levels;++level)
        bytes+=uint64_t(std::max(1u,image.width>>level))*std::max(1u,image.height>>level)*4;
    return bytes;
}
struct MeshSubmitError : std::runtime_error {
    using std::runtime_error::runtime_error;
};
bool Display::stage_mesh(const std::string& key,const MeshData& mesh,uint64_t cache_budget,uint64_t frame_budget) {
    // Never evict a backtracking cache entry for speculative work.
    if(staging_failed || mesh.animation || meshes.contains(key) || spare_meshes.contains(key) || staged_meshes.contains(key) ||
       spare_meshes.size()+staged_meshes.size()>=128) return false;
    uint64_t bytes=mesh.vertices.size()*sizeof(Vertex)+mesh.indices.size()*sizeof(uint32_t);
    for(size_t i=0;i<mesh.images.size();++i) bytes+=image_bytes(mesh.images[i],image_levels(mesh,i));
    if(bytes>frame_budget || cached_mesh_bytes+staged_bytes+bytes>cache_budget) return false;
    try {
        auto prepared=upload_mesh(mesh,&staged_textures);
        if(!staged_meshes.emplace(key,std::move(prepared)).second) return false;
        staged_bytes+=bytes;
        return true;
    } catch(const MeshSubmitError& error) {
        staging_failed=true;
        SDL_LogWarn(SDL_LOG_CATEGORY_RENDER,"GPU mesh staging disabled after submission failed: %s",error.what());
        return false;
    } catch(const std::runtime_error&) {
        // A speculative failure must not prevent drawing the active cell.
        return false;
    }
}
std::shared_ptr<GpuMesh> Display::upload_mesh(const MeshData& mesh,SharedTextures* shared) {
    auto result=std::make_shared<GpuMesh>(); result->gpu=gpu;
    std::vector<uint32_t> bindings;
    if(mesh.animation) bindings=prepare_animation(*result,mesh);
    const bool compute=result->skin_pipeline!=nullptr;
    const auto vertex_bytes=mesh.vertices.size()*(compute?sizeof(RigidVertex):sizeof(Vertex));
    const auto weight_bytes=result->influences.size()*sizeof(SkinInfluence);
    const auto vbytes=static_cast<Uint32>(vertex_bytes+weight_bytes);
    const auto ibytes=static_cast<Uint32>(mesh.indices.size()*sizeof(uint32_t));
    result->resource_bytes=uint64_t(vbytes)+ibytes;
    SDL_GPUBufferCreateInfo vi{compute?SDL_GPU_BUFFERUSAGE_COMPUTE_STORAGE_READ:SDL_GPU_BUFFERUSAGE_VERTEX,vbytes,0};
    SDL_GPUBufferCreateInfo ii{SDL_GPU_BUFFERUSAGE_INDEX,ibytes,0};
    result->vertex=SDL_CreateGPUBuffer(gpu,&vi); result->index=SDL_CreateGPUBuffer(gpu,&ii);
    require(result->vertex && result->index);
    SDL_GPUTransferBufferCreateInfo ti{SDL_GPU_TRANSFERBUFFERUSAGE_UPLOAD,vbytes+ibytes,0};
    auto* transfer=SDL_CreateGPUTransferBuffer(gpu,&ti); require(transfer!=nullptr);
    auto release_transfer=[this](SDL_GPUTransferBuffer* value) { SDL_ReleaseGPUTransferBuffer(gpu,value); };
    std::unique_ptr<SDL_GPUTransferBuffer,decltype(release_transfer)> owner(transfer,release_transfer);
    auto* memory=static_cast<char*>(SDL_MapGPUTransferBuffer(gpu,transfer,false)); require(memory!=nullptr);
    if(compute) {
        for(size_t i=0;i<bindings.size();++i) {
            const auto& a=mesh.vertices[i];
            RigidVertex v{{mesh.deformation[i].position,bindings[i]},a.r,a.g,a.b,a.a,a.u,a.v};
            std::memcpy(memory+i*sizeof(v),&v,sizeof(v));
        }
        if(weight_bytes) std::memcpy(memory+vertex_bytes,result->influences.data(),weight_bytes);
    } else std::memcpy(memory,mesh.vertices.data(),vbytes);
    std::memcpy(memory+vbytes,mesh.indices.data(),ibytes);
    SDL_UnmapGPUTransferBuffer(gpu,transfer);
    // Cancel an unfinished command before releasing its transfer buffers.
    std::vector<decltype(owner)> uploads;
    uploads.reserve(mesh.images.size());
    auto* command=SDL_AcquireGPUCommandBuffer(gpu); require(command!=nullptr);
    auto cancel=[](SDL_GPUCommandBuffer* value) { SDL_CancelGPUCommandBuffer(value); };
    std::unique_ptr<SDL_GPUCommandBuffer,decltype(cancel)> command_owner(command,cancel);
    const auto submit=[&] {
        // SDL consumes the command even when the driver rejects submission.
        if(!SDL_SubmitGPUCommandBuffer(command_owner.release())) throw MeshSubmitError(SDL_GetError());
        owner.reset();
        uploads.clear();
    };
    auto* copy=SDL_BeginGPUCopyPass(command);
    require(copy!=nullptr);
    SDL_GPUTransferBufferLocation vl{transfer,0}, il{transfer,vbytes};
    SDL_GPUBufferRegion vr{result->vertex,0,vbytes}, ir{result->index,0,ibytes};
    SDL_UploadToGPUBuffer(copy,&vl,&vr,false); SDL_UploadToGPUBuffer(copy,&il,&ir,false);
    SDL_EndGPUCopyPass(copy);
    // Batch ordinary models in one submission. Limit transfer data retained
    // by each open command to one large texture or the geometry buffer.
    constexpr uint64_t batch_limit=64ull*1024*1024;
    uint64_t batch_bytes=uint64_t(vbytes)+ibytes;
    for(size_t i=0;i<mesh.images.size();++i) {
        const auto& image=mesh.images[i];
        const bool normal=std::any_of(mesh.materials.begin(),mesh.materials.end(),[&](const auto& m){return m.normal_image==i;});
        const auto levels=image_levels(mesh,i);
        result->resource_bytes+=image_bytes(image,levels);
        result->texels.emplace_back(1.f/image.width,1.f/image.height);
        const auto format=normal ? SDL_GPU_TEXTUREFORMAT_R8G8B8A8_UNORM : SDL_GPU_TEXTUREFORMAT_R8G8B8A8_UNORM_SRGB;
        // Filtering and addressing stay with the material.
        const TextureKey key{image.previous ? image.previous->surface : image.surface,format,levels};
        if(shared) {
            auto existing=shared->find(key);
            if(existing!=shared->end()) {
                if(auto texture=existing->second.lock()) {
                    result->textures.push_back(std::move(texture));
                    continue;
                }
            }
        }
        // An earlier mesh uploaded this image with a different view. Decode
        // only on a miss and before mapping any transfer buffer.
        const auto source_image=image.previous ? image.previous->decode() : image;
        const size_t bytes=image.bytes();
        if(batch_bytes+bytes>batch_limit) {
            submit();
            command=SDL_AcquireGPUCommandBuffer(gpu); require(command!=nullptr);
            command_owner.reset(command);
            batch_bytes=0;
        }
        batch_bytes+=bytes;
        SDL_GPUTextureCreateInfo info{};
        info.type=SDL_GPU_TEXTURETYPE_2D; info.format=format;
        info.num_levels=levels;
        info.usage=SDL_GPU_TEXTUREUSAGE_SAMPLER | (info.num_levels>1 ? SDL_GPU_TEXTUREUSAGE_COLOR_TARGET : 0);
        info.width=image.width; info.height=image.height; info.layer_count_or_depth=1;
        info.sample_count=SDL_GPU_SAMPLECOUNT_1;
        auto* texture=SDL_CreateGPUTexture(gpu,&info); require(texture!=nullptr);
        GpuTexture owned(texture,[device=gpu](SDL_GPUTexture* t){SDL_ReleaseGPUTexture(device,t);});
        result->textures.push_back(owned);
        if(shared) shared->insert_or_assign(key,owned);
        SDL_GPUTransferBufferCreateInfo upload_info{SDL_GPU_TRANSFERBUFFERUSAGE_UPLOAD,Uint32(bytes),0};
        std::unique_ptr<SDL_GPUTransferBuffer,decltype(release_transfer)> upload(SDL_CreateGPUTransferBuffer(gpu,&upload_info),release_transfer);
        require(upload!=nullptr);
        auto* pixels=SDL_MapGPUTransferBuffer(gpu,upload.get(),false); require(pixels!=nullptr);
        source_image.copy_to(pixels);
        SDL_UnmapGPUTransferBuffer(gpu,upload.get());
        auto* copy_texture=SDL_BeginGPUCopyPass(command); require(copy_texture!=nullptr);
        SDL_GPUTextureTransferInfo source{}; source.transfer_buffer=upload.get();
        source.pixels_per_row=image.width; source.rows_per_layer=image.height;
        SDL_GPUTextureRegion region{}; region.texture=texture; region.w=image.width; region.h=image.height; region.d=1;
        SDL_UploadToGPUTexture(copy_texture,&source,&region,false); SDL_EndGPUCopyPass(copy_texture);
        if(info.num_levels>1) SDL_GenerateMipmapsForGPUTexture(command,texture);
        uploads.push_back(std::move(upload));
    }
    submit();
    result->samplers.reserve(mesh.materials.size());
    for(const auto& material:mesh.materials) {
        auto* sampler=SDL_CreateGPUSampler(gpu,&material.sampler); require(sampler!=nullptr);
        result->samplers.push_back(sampler);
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
    return result;
}
bool PoseBounds::outside_view(const glm::mat4& clip,glm::vec3 padding) const {
    // Clip-space plane tests against the support point of the local AABB.
    const auto rows=glm::transpose(clip);
    for(const auto& plane:{rows[3]+rows[0],rows[3]-rows[0],rows[3]+rows[1],
                           rows[3]-rows[1],rows[2],rows[3]-rows[2]}) {
        const auto corner=glm::mix(minimum-padding,maximum+padding,glm::greaterThan(glm::vec3(plane),glm::vec3(0)));
        if(glm::dot(plane,glm::vec4(corner,1))<-.001f) return true;
    }
    return false;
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
    SharedTextures shared;
    for(const auto& [key,mesh]:data) prepared.emplace(key,upload_mesh(mesh,&shared));
    require(SDL_WaitForGPUIdle(gpu));
    return prepared;
}
void Display::commit_upload(std::map<std::string,std::shared_ptr<GpuMesh>>&& prepared) noexcept {
    staged_textures.clear();
    staged_meshes.clear();
    staged_bytes=staged_hits=0;
    spare_meshes.clear();
    retirement_order.clear();
    cached_mesh_bytes=stream_reuses=stream_load_ns=stream_upload_ns=stream_loads=0;
    lod_history.clear();
    temporal.reset();
    temporal_failed=false;
    ray_query.reset(); scene_effects.reset(); reflections.reset();
    shelter.reset();
    shadow_map.reset(); deformations.clear(); meshes.swap(prepared);
    needs_initial_frame=true; auto_frame=true;
}
bool Display::stream_meshes(const Ctx& ctx,const std::filesystem::path& root,
                            std::map<std::string,MeshData>* prefetched,std::set<std::string>* adjacent) {
    const auto required=ResidentMeshes(ctx);
    const auto& config=FeatureMetadata(ctx).at("gameplay").at("world_streaming");
    const uint64_t budget=config.value("cache_mib",0u)*1024ull*1024ull;
    stream_reuses=stream_load_ns=stream_upload_ns=stream_loads=0;
    staged_hits=0;
    // Build the delta before retiring any live buffers. SDL orders uploads before
    // the next submitted draw and defers destruction of in-flight resources.
    std::map<std::string,std::shared_ptr<GpuMesh>> added;
    // Only compressed keys and texture handles survive each synchronous upload.
    ModelImages sources;
    SharedTextures textures;
    // Deferred models may reference a surface already uploaded by this
    // batch. A same-cell spawn leaves the batch available for later frames.
    if(prefetched) textures.swap(staged_textures);
    for(const auto& key:required) {
        if(meshes.contains(key)) continue;
        if(auto spare=spare_meshes.find(key);spare!=spare_meshes.end()) {
            added.emplace(key,spare->second.mesh);
            continue;
        }
        // Spawning an entity can make a neighbor's mesh resident without
        // moving the camera or retiring the current prefetch batch.
        if(auto staged=staged_meshes.find(key);staged!=staged_meshes.end()) {
            added.emplace(key,staged->second);
            continue;
        }
        MeshData mesh;
        if(prefetched && prefetched->contains(key)) {
            mesh=std::move(prefetched->extract(key).mapped());
        } else {
            const auto start=SDL_GetTicksNS();
            const auto path=std::filesystem::weakly_canonical(root/std::filesystem::u8path(key));
            mesh=LoadGltf(path,image_decoders.get(),&sources);
            stream_load_ns+=SDL_GetTicksNS()-start;
            ++stream_loads;
        }
        const auto start=SDL_GetTicksNS();
        added.emplace(key,upload_mesh(mesh,&textures));
        stream_upload_ns+=SDL_GetTicksNS()-start;
    }
    // Commit cache hits only after every incoming model has loaded successfully.
    for(const auto& [key,mesh]:added) {
        if(auto spare=spare_meshes.find(key);spare!=spare_meshes.end()) {
            retirement_order.erase(spare->second.position);
            spare_meshes.erase(spare);
            cached_mesh_bytes-=mesh->resource_bytes;
            ++stream_reuses;
        } else if(staged_meshes.erase(key)) {
            staged_bytes-=mesh->resource_bytes;
            ++staged_hits;
        }
    }
    if(prefetched) {
        staged_meshes.clear();
        staged_bytes=0;
    }
    // Evict as we retire meshes, so a large cell cannot grow the cache unbounded.
    const auto trim_cache=[&] {
        while(cached_mesh_bytes+staged_bytes>budget || spare_meshes.size()+staged_meshes.size()>128) {
            if(!staged_meshes.empty()) {
                auto staged=std::prev(staged_meshes.end());
                staged_bytes-=staged->second->resource_bytes;
                staged_meshes.erase(staged);
                continue;
            }
            auto oldest=spare_meshes.find(retirement_order.front());
            cached_mesh_bytes-=oldest->second.mesh->resource_bytes;
            spare_meshes.erase(oldest);
            retirement_order.pop_front();
        }
    };
    trim_cache();
    const auto removed=std::erase_if(meshes,[&](const auto& entry) {
        const auto& [key,mesh]=entry;
        if(key.starts_with("@") || required.contains(key)) return false;
        if(budget && !mesh->animation && mesh->resource_bytes<=budget) {
            auto position=retirement_order.insert(retirement_order.end(),key);
            spare_meshes.emplace(key,SpareMesh{mesh,position});
            cached_mesh_bytes+=mesh->resource_bytes;
            trim_cache();
        }
        return true;
    });
    if(adjacent) std::erase_if(*adjacent,[&](const auto& key){ return spare_meshes.contains(key); });
    if(!removed && added.empty()) return false;
    meshes.merge(added);
    ray_query.reset();
    shelter.reset();
    shadow_map.reset();
    reflections.reset();
    return true;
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
    for(const auto& mesh:ResidentMeshes(ctx))
        if(!meshes.contains(mesh)) throw std::runtime_error("Saved mesh is absent from the loaded GPU resource library");
    for(const auto& asset:SpriteAssets(ctx))
        if(!meshes.contains("@sprite:"+asset.at("id").get<std::string>())) throw std::runtime_error("Saved sprite is absent from the loaded GPU resource library");
    for(const auto& entity:RenderEntities(ctx))
        if(!meshes.contains(entity.mesh)) throw std::runtime_error("Saved entity refers to an unavailable GPU resource");
}
void GpuDeformation::sample(AnimationPose next) {
    sampled=true;
    const bool same=next.nodes==pose.nodes && next.skins==pose.skins;
    pose_changed=!uploaded || !same;
    if(same) return;
    pose=std::move(next);
    uploaded=false;
    bounds={};
    for(const auto& joint:mesh->joint_bounds) {
        const auto& matrix=joint.skin<0 ? pose.nodes.at(joint.joint_or_node)
                                       : pose.skins.at(joint.skin).at(joint.joint_or_node);
        glm::vec3 lo(matrix[3]),hi(matrix[3]);
        for(int i=0;i<3;++i) {
            const auto a=glm::vec3(matrix[i])*joint.bounds.minimum[i];
            const auto b=glm::vec3(matrix[i])*joint.bounds.maximum[i];
            lo+=glm::min(a,b);
            hi+=glm::max(a,b);
        }
        bounds.include(lo);
        bounds.include(hi);
    }
}
void Display::update_animations(const Ctx& ctx,const std::vector<RenderEntity>& entities) {
    // Only exact playback matches share a pose. Clocks and event handlers
    // remain per entity, and a diverging playback gets a separate buffer.
    using Key=std::tuple<const GpuMesh*,std::string_view,double,std::string_view,size_t,double,bool,double,double>;
    std::map<Key,std::shared_ptr<GpuDeformation>> poses;
    auto last=std::move(deformations);
    deformations.clear();
    for(auto& [id,item]:last) {
        item->sampled=false;
        item->mesh->spare_skins.clear();
    }
    const AnimationPlayer rest;
    for(const auto& entity:entities) {
        const auto& mesh=meshes.at(entity.mesh);
        if(!mesh->animation) continue;
        const auto it=ctx.animation.players.find(entity.id);
        const auto& p=it!=ctx.animation.players.end() && it->second.mesh==entity.mesh ? it->second : rest;
        auto& item=poses[{mesh.get(),p.clip,p.time,p.blend_clip,p.blend_index,p.blend_time,
                          p.blend_loop,p.blend_elapsed,p.blend_duration}];
        auto old=last.find(entity.id);
        if(!item) {
            if(old!=last.end() && old->second->mesh==mesh && !old->second->sampled) item=old->second;
            else {
                item=std::make_shared<GpuDeformation>();
                item->gpu=gpu;
                item->mesh=mesh;
                item->parts=mesh->parts;
            }
            item->sample(EntityAnimationPose(ctx,{entity.id},*mesh->animation));
            if(!item->uploaded && mesh->skin_pipeline) {
                // Paused poses keep their slice. Recycle only a completely
                // vacated group, before its next frame's first vertex bind.
                if(item->group.use_count()==1) mesh->spare_skins.push_back(std::move(item->group));
                item->group.reset();
            }
        }
        if(old==last.end() || old->second!=item) item->pose_changed=true;
        deformations.emplace(entity.id,item);
    }
}
// Each pass discovers its visible poses as it records draws. Record their
// transfers together and submit them ahead of the frame's graphics commands.
struct AnimationUploads {
    GpuTimer* timer;
    SDL_GPUCommandBuffer* command=nullptr;
    SDL_GPUCopyPass* copy=nullptr;
    RigidPass rigid;
    std::vector<GpuDeformation*> pending;
    std::vector<VisibleDraw> visible;
    size_t compute_poses=0;
    uint64_t bytes=0;

    explicit AnimationUploads(GpuTimer* timer):timer(timer) {}

    void record(size_t first) {
        if(first==pending.size()) return;
        if(!command) {
            command=SDL_AcquireGPUCommandBuffer(pending[first]->gpu);
            require(command!=nullptr);
            if(timer) timer->begin_animation(command);
        }
        // Only reorder uploads. Interleaved models share full compute buffers
        // while the camera, shadow and mirror keep their original draw order.
        auto by_mesh=[](auto* a,auto* b) { return a->mesh<b->mesh; };
        if(!std::is_sorted(pending.begin()+first,pending.end(),by_mesh))
            std::stable_sort(pending.begin()+first,pending.end(),by_mesh);
        while(first<pending.size()) {
            const auto& mesh=*pending[first]->mesh;
            size_t end=first+1;
            while(end<pending.size() && pending[end]->mesh.get()==&mesh) ++end;
            if(mesh.skin_pipeline) {
                if(copy) SDL_EndGPUCopyPass(std::exchange(copy,nullptr));
                compute_poses+=end-first;
                rigid.record(command,std::span(pending).subspan(first,end-first));
                first=end;
            } else {
                if(!copy) {
                    copy=SDL_BeginGPUCopyPass(command);
                    require(copy!=nullptr);
                }
                bytes+=(end-first)*mesh.vertices.size()*sizeof(Vertex);
                for(;first<end;++first) pending[first]->upload(copy);
            }
        }
    }
    bool submit() {
        if(!command) return false;
        if(copy) SDL_EndGPUCopyPass(std::exchange(copy,nullptr));
        bytes+=rigid.bytes;
        if(timer) timer->mark(command,5);
        require(SDL_SubmitGPUCommandBuffer(std::exchange(command,nullptr)));
        pending.clear();
        return true;
    }
    ~AnimationUploads() {
        if(copy) SDL_EndGPUCopyPass(copy);
        if(command) SDL_CancelGPUCommandBuffer(command);
        for(auto* item:pending) item->uploaded=false;
    }
};

const std::vector<VisibleDraw>& Display::prepare_draws(AnimationUploads& uploads,const std::vector<RenderEntity>& entities,
                                                       const glm::mat4& vp,DrawPass pass,const std::string& surface) {
    const auto first=uploads.pending.size();
    auto& visible=uploads.visible;
    visible.clear();
    for(const auto& entity:entities) {
        if(pass==DrawPass::Shadow && (entity.sprite || (entity.material && entity.material->alpha_mode=="blend"))) continue;
        if(pass==DrawPass::Mirror && entity.id==surface) continue;
        const bool water=pass==DrawPass::Camera && entity.id==surface;
        const auto& mesh=*meshes.at(entity.mesh);
        auto* pose=mesh.animation?deformations.at(entity.id).get():nullptr;
        if(!water) {
            const auto clip=vp*entity.matrix;
            if(pose) {
                const auto padding=GpuMesh::wind_padding(entity.wind.x,pose->bounds.maximum.y);
                if(pose->bounds.outside_view(clip,padding)) continue;
            } else if(mesh.outside_view(clip,mesh.wind_padding(entity.wind.x))) continue;
        }
        if(pose && !pose->uploaded) {
            uploads.pending.push_back(pose);
            pose->uploaded=true;
        }
        visible.push_back({entity,mesh,pose});
    }
    // Cycle the destination before this pass binds any vertex buffers.
    uploads.record(first);
    return visible;
}
void GpuDeformation::upload(SDL_GPUCopyPass* copy) {
    // Reuse the mesh's staging array. The immutable bindings remain the input
    // for every sample, and each pose owns its uploaded buffer.
    auto& vertices=mesh->vertices;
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
    if(!vertex) {
        SDL_GPUBufferCreateInfo info{SDL_GPU_BUFFERUSAGE_VERTEX,bytes,0};
        vertex=SDL_CreateGPUBuffer(gpu,&info); require(vertex!=nullptr);
    }
    if(!transfer) {
        SDL_GPUTransferBufferCreateInfo info{SDL_GPU_TRANSFERBUFFERUSAGE_UPLOAD,bytes,0};
        transfer=SDL_CreateGPUTransferBuffer(gpu,&info); require(transfer!=nullptr);
    }
    auto* memory=SDL_MapGPUTransferBuffer(gpu,transfer,true); require(memory!=nullptr);
    std::memcpy(memory,vertices.data(),bytes); SDL_UnmapGPUTransferBuffer(gpu,transfer);
    SDL_GPUTransferBufferLocation source{transfer,0}; SDL_GPUBufferRegion destination{vertex,0,bytes};
    SDL_UploadToGPUBuffer(copy,&source,&destination,true);
}
void Display::render(Ctx& ctx,EntityRef preview,const std::filesystem::path& thumbnail,bool show_hud) {
    acquire_ns=submit_ns=0;
    auto entities=RenderEntities(ctx);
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
    } else {
        const auto begin=SDL_GetTicksNS();
        if(!SDL_WaitAndAcquireGPUSwapchainTexture(command,window,&swap,&w,&h)) {
            SDL_CancelGPUCommandBuffer(command); throw std::runtime_error(SDL_GetError());
        }
        acquire_ns=SDL_GetTicksNS()-begin;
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
    auto air=SceneAtmosphere(three_d.value("atmosphere",Json::object()),ctx);
    const bool authored_air=air.sun.w>0;
    const auto weather=three_d.contains("weather")?SceneWeather(three_d.at("weather"),ctx,air):Weather{};
    float gust=weather.gust;
    const auto wind=three_d.value("wind",Json::object());
    if(auto it=ctx.variables.find(wind.value("gust_variable",std::string{}));it!=ctx.variables.end()) {
        if(auto stamp=std::get_if<double>(&it->second)) {
            const double age=ctx.time-*stamp;
            if(age>=0 && age<4) gust=std::max(gust,float(std::sin(age*3.14159/4)*std::exp(-age*.35)));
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
    const bool has_effects=!effects.empty() || weather.particles>0;
    if(changed || !has_effects) scene_effects.reset();
    if(!scene_effects && has_effects) scene_effects=std::make_unique<SceneEffects>(gpu,scene_format);
    if(changed_reflection || changed || w!=width || h!=height || sw!=scene_width || sh!=scene_height) {
        temporal.reset();
        temporal_failed=false;
        lod_history.clear();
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
    const glm::vec2 wind_sample{wind.value("strength",.08f)*(1+gust*3),float(ctx.time*wind.value("speed",2.4))};
    const auto& program=three_d.contains("surface_program") ? three_d.at("surface_program") : empty;
    const auto target_material=program.value("material",std::string{});
    const bool vertex_wind=program.value("vertex_wind",false);
    auto receives_surface=[&](const RenderEntity& e) {
        return target_material.empty() || (e.material && GetMaterial(ctx,{e.id})==target_material);
    };
    if(!wind.empty()) {
        const auto tag=wind.value("tag",std::string("wind"));
        for(auto& e:entities) if(HasEntityTag(ctx,{e.id},tag))
            e.wind=wind_sample;
    }
    // Use the same wind sample in the main, shadow, reflection and motion passes.
    if(vertex_wind && !target_material.empty())
        for(auto& e:entities) if(receives_surface(e)) e.wind=wind_sample;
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
    const auto camera_id=selected ? GetActiveCamera(ctx).id : std::string{};
    if(!inspector && lod_camera!=camera_id) {
        lod_history.clear();
        lod_camera=camera_id;
    }
    if(auto lod=three_d.find("lod");lod!=three_d.end()) {
        ++lod_frame;
        const auto& levels=lod->at("models");
        const float radius=lod->value("radius",25.f);
        const auto& thresholds=lod->contains("screen_pixels")?lod->at("screen_pixels"):empty;
        const float bias=lod->value("pixel_bias",1.f);
        const float margin=std::clamp(lod->value("hysteresis",.08f),0.f,.4f);
        std::map<std::string,std::string> upgrades;
        if(lod->value("enhance_near",false)) {
            for(const auto& [detail,coarse]:levels.items())
                if(!thresholds.contains(detail)) upgrades.emplace(coarse.get<std::string>(),detail);
        }
        for(auto& e:entities) {
            if((!levels.contains(e.mesh) && !upgrades.contains(e.mesh)) || meshes.at(e.mesh)->animation) continue;
            LodState temporary;
            auto& state=inspector?temporary:lod_history[e.id];
            if(state.source!=e.mesh) state=LodState{e.mesh};
            state.seen=lod_frame;
            // Keep one mesh per instance. Crossing back requires leaving the
            // dead band, so camera jitter cannot alternate two mesh batches.
            auto threshold=[margin](float limit,std::optional<bool> was_below) {
                if(!was_below) return limit;
                return limit*(*was_below?1.f+margin:1.f-margin);
            };
            const float distance=glm::distance(eye,glm::vec3(e.matrix[3]));
            auto chosen=e.mesh;
            const bool near_detail=distance<=threshold(radius,state.near);
            state.near=near_detail;
            if(auto upgrade=upgrades.find(chosen);upgrade!=upgrades.end() && near_detail)
                chosen=upgrade->second;
            else if(levels.contains(chosen) && !thresholds.contains(chosen) && !near_detail)
                chosen=levels.at(chosen).get<std::string>();
            if(auto limit=thresholds.find(chosen);limit!=thresholds.end() && levels.contains(chosen) && meshes.contains(chosen)) {
                const auto pixels=meshes.at(chosen)->screen_pixels(projection*view*e.matrix,glm::vec2(sw,sh));
                const bool coarse=pixels<threshold(limit->get<float>()*bias,state.coarse);
                state.coarse=coarse;
                if(coarse) chosen=levels.at(chosen).get<std::string>();
            } else state.coarse.reset();
            auto model=meshes.find(chosen);
            if(chosen!=e.mesh && model!=meshes.end() && !model->second->animation) {
                e.mesh=chosen;
                ++lod_swaps;
            }
        }
        if(!inspector) std::erase_if(lod_history,[&](const auto& item){return item.second.seen!=lod_frame;});
    } else lod_history.clear();
    update_animations(ctx,entities);
    AnimationUploads uploads(timed?gpu_timer.get():nullptr);
    ShadowUniforms shadows;
    const bool precipitation=weather.motion.x>0 && weather.motion.z!=2;
    if(precipitation && (weather.particles || weather.surface.x>0 || weather.surface.y>0)) {
        if(!shelter) shelter=std::make_unique<WeatherShelter>(gpu);
        shelter->update(*this,command,entities,eye,{weather.sky.z,-weather.motion.x,weather.sky.w},water_id);
        shadows.shelter=shelter->projection;
    } else {
        shelter.reset();
    }
    const auto& authored=three_d.contains("lights")?three_d.at("lights"):empty;
    const bool has_air=air.sun.w>0;
    // A weather backdrop must not displace a scene light or switch on PBR at the first drop.
    const bool use_scene_lights=authored_air || !authored.empty();
    const auto limit=std::clamp(three_d.value("light_budget",4),1,ShadowUniforms::MaxLights);
    const auto& settings=three_d.contains("shadows")?three_d.at("shadows"):empty;
    auto vector3=[](const Json& light,const char* key,glm::vec3 fallback) {
        const auto it=light.find(key);
        if(it==light.end()) return fallback;
        const auto& v=*it;
        return glm::vec3(v.at(0).get<float>(),v.at(1).get<float>(),v.at(2).get<float>());
    };
    auto add_light=[&](const Json& light,bool atmospheric) {
        const float intensity=atmospheric?air.sun.w:light.value("intensity",1.f);
        if(intensity<=0) return;
        const auto color=atmospheric?glm::vec3(air.sun):vector3(light,"color",glm::vec3(1));
        if(glm::all(glm::lessThanEqual(color,glm::vec3(0)))) return;
        const auto kind=atmospheric?"directional":light.value("kind","directional");
        const bool local=kind!="directional" && light.contains("position");
        const auto direction=atmospheric?glm::vec3(air.direction):vector3(light,"direction",{.3f,.8f,.5f});
        const int index=int(shadows.count.x++);
        auto& slot=shadows.lights[index];
        slot.color_kind={color,local?1.f:0.f};
        slot.direction_intensity={local?vector3(light,"position",{}):direction,intensity};
        if(!atmospheric && has_air && kind=="directional")
            slot.direction_intensity.w*=authored_air?air.zenith.w:1.f-.87f*weather.sky.x+weather.sky.y;
        if(glm::length(direction)<.0001f) return;
        const auto dir=glm::normalize(direction);
        if(kind=="spot") slot.cone=glm::vec4(dir,std::cos(glm::radians(light.value("angle",30.f))));
        if(kind=="directional" && light.value("casts_shadow",false) && shadows.settings.x<0) {
            const int side=settings.value("resolution",512);
            if(!shadow_map || shadow_map->side!=side) shadow_map=std::make_unique<ShadowMap>(gpu,side);
            shadows.splits.w=settings.value("soft_filter",false)?1.f:0.f;
            shadows.settings={float(index),0,settings.value("bias",.0006f),float(settings.value("debug",0))};
            shadow_map->render(*this,uploads,command,entities,view,projection,dir,settings.value("distance",40.f),shadows,ctx.time,settings.value("refresh_hz",0));
        }
    };
    auto sun=authored.end();
    if(authored_air) {
        sun=std::find_if(authored.begin(),authored.end(),[](const Json& l){return l.value("kind","")=="directional";});
        add_light(sun==authored.end()?empty:*sun,true);
    }
    if(!use_scene_lights) add_light(empty,false);
    for(auto it=authored.begin();it!=authored.end() && shadows.count.x<limit;++it)
        if(it!=sun) add_light(*it,false);
    const bool simple=!has_air && !use_scene_lights && water_id.empty() && environment.empty() &&
                      weather.surface.x==0 && weather.surface.y==0 &&
                      !three_d.contains("pbr") && !three_d.contains("surface_program") &&
                      std::none_of(entities.begin(),entities.end(),[](const RenderEntity& e) {
                          return e.material && e.material->metallic>=0;
                      });
    const bool wants_taa=hdr && post.value("taa",false) && !inspector;
    MeshPipelines* shaders=nullptr;
    if(!wants_taa) {
        temporal.reset();
        temporal_failed=false;
    } else if(!temporal_failed) {
        try {
            if(!temporal) {
                temporal=std::make_unique<TemporalAA>(gpu);
                temporal->initialize(sw,sh);
            }
            shaders=&scene_pipelines(simple,true);
        } catch(const std::runtime_error& error) {
            SDL_LogWarn(SDL_LOG_CATEGORY_RENDER,"TAA unavailable, using FXAA: %s",error.what());
            temporal.reset();
            temporal_failed=true;
        }
    }
    if(!shaders) shaders=&scene_pipelines(simple,false);
    const auto stable_projection=projection;
    SDL_GPUColorTargetInfo targets[2]={color,{}};
    if(temporal) {
        projection=temporal->begin(camera_id,view,projection,ctx.time);
        targets[1].texture=temporal->motion;
        targets[1].load_op=SDL_GPU_LOADOP_CLEAR;
        targets[1].store_op=SDL_GPU_STOREOP_STORE;
        depth_info.store_op=SDL_GPU_STOREOP_STORE;
    }
    auto* pass=SDL_BeginGPURenderPass(command,targets,temporal?2:1,&depth_info); require(pass!=nullptr);
    if((has_air || !entities.empty() || !environment.empty() || (gizmo && gizmo->active())) && (!selected || camera)) {
        inverse_view_projection=glm::inverse(stable_projection*view); pick_camera_valid=true;
        editor_view=view; editor_projection=stable_projection;
        glm::vec4 pbr(-1.f,1.f,0.f,0.f), scene_emission(0.f);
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
        }
        if(use_scene_lights) pbr.z=1.f;
        if(!shaders->basic) SDL_PushGPUFragmentUniformData(command,2,&shadows,sizeof(shadows));
        const GpuMesh* feature_normal=nullptr;
        if(!feature_normal_map.empty()) {
            if(auto found=meshes.find("@pbr_normal:"+feature_normal_map); found!=meshes.end()) feature_normal=found->second.get();
        }
        struct Draw {
            const RenderEntity* instance;
            const GpuMesh* mesh;
            const MeshPart* part;
            SDL_GPUBufferBinding vertex;
            float z;
            bool multi_pose;
            bool pose_changed;
            bool surface_enabled;
        };
        std::vector<Draw> opaque,transparent;
        const auto& visible=prepare_draws(uploads,entities,projection*view,DrawPass::Camera,water_id);
        culled=entities.size()-visible.size();
        for(const auto& [instance,mesh,deformation]:visible) {
            const bool surface_enabled=!program.empty() && receives_surface(instance);
            for(const auto& part:deformation ? deformation->parts : mesh.parts) {
                const float z=(view*instance.matrix*glm::vec4(part.center,1.f)).z;
                const bool blend=instance.material ? instance.material->alpha_mode=="blend" : mesh.materials[part.material].alpha_mode==2;
                auto& list=blend ? transparent : opaque;
                const bool multi_pose=deformation && deformation->group && deformation->group->capacity>1 && instance.id!=water_id;
                list.push_back({&instance,&mesh,&part,deformation ? deformation->binding() : SDL_GPUBufferBinding{mesh.vertex,0},
                                z,multi_pose,deformation && deformation->pose_changed,surface_enabled});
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
        // SurfaceGraph.hlsli packs the active instructions first, then up to
        // eight XZ rectangles and nine scalar levels (background first).
        static_assert(std::tuple_size_v<decltype(weather.levels.regions)> == 8);
        constexpr int max_surface_ops=48;
        struct SurfaceUniforms { glm::ivec4 header{0}; glm::vec4 data[2*max_surface_ops+8+3]{}; } surface;
        const GpuMesh* detail=nullptr;
        int opacity_register=-1;
        if(!program.empty()) {
            if(program.contains("detail_sprite"))
                detail=meshes.at("@sprite:"+program.at("detail_sprite").get<std::string>()).get();
            const auto& ops=program.at("instructions");
            if(!ops.is_array() || ops.empty() || ops.size()>max_surface_ops) throw std::runtime_error("Invalid surface program length");
            surface.header={int(ops.size()),program.at("output").get<int>(),0,0};
            if(surface.header.y<0 || surface.header.y>=surface.header.x) throw std::runtime_error("Invalid surface output");
            opacity_register=program.value("opacity",-1);
            if(opacity_register < -1 || opacity_register>=surface.header.x) throw std::runtime_error("Invalid opacity output");
            for(size_t i=0;i<ops.size();++i) {
                const auto& op=ops[i].at(0);
                const int code=op.at(0).get<int>();
                // Keep the arity table in sync with editor/core/surface_graph.py.
                constexpr int inputs[]={0,0,0,0,2,2,2,1,1,0,1,1,2,1,1,1,3,0,1,2,1,0,1,1,1,0};
                if(code<0 || size_t(code)>=std::size(inputs)) throw std::runtime_error("Unknown surface operation");
                if(code==14 && !detail) throw std::runtime_error("Surface detail texture missing");
                for(int j=1;j<=3;++j) {
                    int r=op.at(j).get<int>();
                    if(r<0 || (j<=inputs[code] && r>=int(i))) throw std::runtime_error("Invalid surface register");
                    surface.data[2*i][j]=float(r);
                }
                surface.data[2*i][0]=float(code);
                for(int j=0;j<4;++j) {
                    surface.data[2*i+1][j]=ops[i].at(1).at(j).get<float>();
                }
            }
        }
        if(!shaders->basic) {
            int rows=surface.header.x*2;
            const auto& levels=weather.levels;
            if(levels.count && (weather.surface.x>0 || weather.surface.y>0)) {
                surface.header.z=int(levels.count);
                surface.header.w=rows+surface.header.z;
                auto* amounts=surface.data+surface.header.w;
                amounts[0].x=float(levels.background);
                for(int i=0;i<surface.header.z;++i) {
                    surface.data[rows+i]=levels.regions[i].bounds;
                    amounts[(i+1)/4][(i+1)%4]=float(levels.regions[i].amount);
                }
                rows=surface.header.w+1+surface.header.z/4;
            }
            SDL_PushGPUFragmentUniformData(command,1,&surface,sizeof(glm::ivec4)+rows*sizeof(glm::vec4));
        }
        SDL_PushGPUVertexUniformData(command,1,water_gpu.cells.data(),water_id.empty()?sizeof(glm::vec4):sizeof(water_gpu.cells));
        constexpr size_t batch_limit=TemporalAA::batch_limit; // Matches Mesh.vert.hlsl.
        bool write_motion=bool(temporal);
        auto draw=[&](const Draw* batch,size_t count,bool skin) {
            const auto& item=batch[0];
            const auto& instance=*item.instance; const auto& mesh=*item.mesh; const auto& part=*item.part;
            struct Transforms { glm::mat4 vp; glm::vec4 uv, waves; glm::mat4 models[batch_limit]; };
            static_assert(sizeof(Transforms)<=4096 && sizeof(TemporalAA::Previous)<=4096);
            Transforms transform;
            transform.vp=projection*view;
            const bool is_water=instance.id==water_id;
            transform.uv=instance.uv;
            transform.waves=glm::vec4(is_water?1.f:0.f,instance.wind.x,instance.wind.y,water_gpu.parameters.x);
            for(size_t i=0;i<count;++i) transform.models[i]=batch[i].instance->matrix;
            SDL_PushGPUVertexUniformData(command,0,&transform,Uint32(offsetof(Transforms,models)+count*sizeof(glm::mat4)));
            if(write_motion) {
                TemporalAA::Previous previous;
                for(size_t i=0;i<count;++i) {
                    temporal->previous(previous,i,*batch[i].instance);
                    // The old world matrix alone cannot reproject deformed vertices.
                    // Zero previous depth tells the resolve pass to use this frame.
                    if(batch[i].pose_changed) previous.models[i]=glm::mat4(0.f);
                }
                SDL_PushGPUVertexUniformData(command,2,&previous,Uint32(offsetof(TemporalAA::Previous,models)+count*sizeof(glm::mat4)));
            }
            const auto& material=mesh.materials[part.material];
            glm::vec4 parameters[15];
            parameters[0]={float(material.alpha_mode),material.alpha_cutoff,material.unlit ? 1.f : 0.f,0};
            parameters[1]=material.base_color;
            parameters[2]={};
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
            SDL_GPUTextureSamplerBinding base{mesh.textures[material.image].get(),mesh.samplers[part.material]};
            // Sprite uniforms follow the common material data in both pipelines.
            const auto& fx=instance.sprite_effects;
            const size_t offset=shaders->basic ? 3 : 12;
            parameters[offset]={float(fx.cool),float(fx.glow),float(fx.point_gain),fx.ink?1.f:0.f};
            parameters[offset+1]=glm::vec4(glm::vec2(fx.displacement),glm::vec2(fx.frequency));
            parameters[offset+2]={float(fx.phase),float(fx.edge),float(ctx.time),item.surface_enabled?float(opacity_register+1):-1.f};
            if(shaders->basic) {
                SDL_PushGPUFragmentUniformData(command,0,parameters,6*sizeof(glm::vec4));
                SDL_BindGPUFragmentSamplers(pass,0,&base,1);
            } else {
                parameters[3]=pbr;
                parameters[4]=scene_emission+glm::vec4(material.emission,0.f);
                parameters[5]=glm::vec4(eye,1.f);
                if(instance.material && instance.material->metallic>=0) {
                    const auto& surface=*instance.material;
                    parameters[3]={surface.metallic,surface.roughness,1.f,0.f};
                    parameters[4]=glm::vec4(surface.emission,0.f);
                } else if(pbr.z!=0 && pbr.x<0) {
                    parameters[3].x=material.metallic;
                    parameters[3].y=material.roughness;
                }
                if(parameters[3].z!=0 && (material.normal_image!=std::numeric_limits<std::size_t>::max() || feature_normal)) parameters[3].w=material.normal_image==std::numeric_limits<std::size_t>::max() ? 1.f : material.normal_scale;
                parameters[8]=air.horizon; parameters[9]=air.zenith; parameters[10]=air.sun;
                parameters[11]=weather.surface;
                parameters[6]=environment_settings;
                parameters[6].z=authored_air?1.f:weather.backdrop;
                parameters[6].w=(is_water && reflect && water_gpu.parameters.y>0 && reflection.value("water_fresnel",false))?1.f:0.f;
                parameters[7]={is_water?1.f+water.value("bed_depth_range",0.f):0.f,water.value("foam",.7f),water_gpu.parameters.z,water_gpu.parameters.w};
                SDL_PushGPUFragmentUniformData(command,0,parameters,sizeof(parameters));
                const auto normal_image=material.normal_image==std::numeric_limits<std::size_t>::max() ? material.image : material.normal_image;
                SDL_GPUTextureSamplerBinding textures[6]={base,
                    {feature_normal ? feature_normal->textures[0].get() : mesh.textures[normal_image].get(),
                     feature_normal ? feature_normal->samplers[0] : mesh.samplers[part.material]},
                    {probe ? probe->textures[0].get() : base.texture,probe ? probe->samplers[0] : mesh.samplers[part.material]},
                    {shadows.settings.x>=0?shadow_map->atlas:base.texture,
                     shadows.settings.x>=0?shadow_map->sampler:mesh.samplers[part.material]},
                    {shelter?shelter->atlas:base.texture,
                     shelter?shelter->sampler:mesh.samplers[part.material]},
                    {detail?detail->textures[0].get():base.texture,detail?detail->samplers[0]:base.sampler}};
                SDL_BindGPUFragmentSamplers(pass,0,textures,6);
            }
            if(skin) {
                // Animated triangles have identity indices. Each instance can start
                // at a different triangle in the same compute output buffer.
                static_assert(sizeof(Vertex)==52 && batch_limit<=64);
                std::array<Uint32,64> first{};
                for(size_t i=0;i<count;++i)
                    first[i]=batch[i].vertex.offset/sizeof(Vertex)+batch[i].part->first;
                SDL_PushGPUVertexUniformData(command,write_motion?3:2,first.data(),Uint32((count+3)/4*16));
                SDL_BindGPUVertexStorageBuffers(pass,0,&item.vertex.buffer,1);
                SDL_DrawGPUPrimitives(pass,part.count,Uint32(count),0,0);
                ++draws;
                triangles+=uint64_t(part.count/3)*count;
                return;
            }
            SDL_GPUBufferBinding vb=item.vertex, ib{mesh.index,0};
            SDL_BindGPUVertexBuffers(pass,0,&vb,1); SDL_BindGPUIndexBuffer(pass,&ib,SDL_GPU_INDEXELEMENTSIZE_32BIT);
            triangles+=part.submit(pass,transform.vp*instance.matrix,mesh.wind_padding(instance.wind.x),Uint32(count),draws,!is_water);
        };
        // Only coalesce adjacent opaque draws. Layer order and alpha blending retain
        // their established semantics, including coplanar meshes and sorted sprites.
        auto compatible=[&](const Draw& a,const Draw& b,bool skin) {
            if(a.surface_enabled!=b.surface_enabled) return false;
            if(skin) {
                if(a.mesh!=b.mesh || a.part->material!=b.part->material || a.part->count!=b.part->count) return false;
            } else if(a.part!=b.part || a.vertex.offset!=b.vertex.offset) return false;
            const auto &x=*a.instance, &y=*b.instance;
            return a.vertex.buffer==b.vertex.buffer && x.id!=water_id && y.id!=water_id && x.material==y.material &&
                   x.wind==y.wind && x.sprite==y.sprite && x.uv==y.uv && x.sorting_layer==y.sorting_layer &&
                   x.sorting_order==y.sorting_order && x.sprite_effects==y.sprite_effects;
        };
        auto* indexed=temporal?shaders->motion:shaders->opaque;
        SDL_GPUGraphicsPipeline* bound=nullptr;
        SDL_GPUGraphicsPipeline* grouped=nullptr;
        for(size_t i=0;i<opaque.size();) {
            const auto& item=opaque[i];
            // Stay on the same pipeline across singletons between batches.
            if(!grouped && item.multi_pose && i+1<opaque.size() && compatible(item,opaque[i+1],true))
                grouped=skin_draw_pipeline(*shaders,write_motion);
            const bool skin=item.multi_pose && grouped;
            auto* selected=skin?grouped:indexed;
            if(bound!=selected) {
                SDL_BindGPUGraphicsPipeline(pass,selected);
                bound=selected;
            }
            size_t count=1;
            while(count<batch_limit && i+count<opaque.size() && compatible(item,opaque[i+count],skin)) ++count;
            draw(&item,count,skin);
            i+=count;
        }
        if(temporal) {
            // Sky, grid and alpha blending must leave the opaque motion data intact.
            SDL_EndGPURenderPass(pass);
            write_motion=false;
            color.load_op=SDL_GPU_LOADOP_LOAD;
            depth_info.load_op=SDL_GPU_LOADOP_LOAD;
            pass=SDL_BeginGPURenderPass(command,&color,1,&depth_info);
            require(pass!=nullptr);
        }
        if((probe || has_air) && environment.value("visible",true)) {
                const bool draw_air=authored_air || !probe;
                if(analytic_sky!=draw_air && sky_pipeline) {
                    SDL_ReleaseGPUGraphicsPipeline(gpu,sky_pipeline); sky_pipeline=nullptr;
                }
                analytic_sky=draw_air;
                if(!sky_pipeline) {
                    auto* vs=LoadDisplayShader(gpu,"Sky.vert.spv",SDL_GPU_SHADERSTAGE_VERTEX,0);
                    auto* fs=LoadDisplayShader(gpu,draw_air?"Atmosphere.frag.spv":"Sky.frag.spv",SDL_GPU_SHADERSTAGE_FRAGMENT,1,draw_air?0:1);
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
                struct Sky { glm::mat4 inverse; glm::vec4 settings; Atmosphere air; glm::vec4 weather,storm; };
                Sky sky{inverse_view_projection,environment_settings,air,weather.sky,weather.storm};
                sky.settings.z=float(ctx.time);
                sky.settings.w=authored_air?1.f:weather.backdrop;
                SDL_PushGPUFragmentUniformData(command,0,&sky,sizeof(sky));

                SDL_BindGPUGraphicsPipeline(pass,sky_pipeline);
                if(!draw_air) {
                    SDL_GPUTextureSamplerBinding sky_texture{probe->textures[0].get(),probe->samplers[0]};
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
        if(!transparent.empty()) SDL_BindGPUGraphicsPipeline(pass,shaders->blended);
        for(const auto& item:transparent) draw(&item,1,false);
    }
    SDL_EndGPURenderPass(pass);
    if(scene_effects) scene_effects->render(*this,command,color.texture,effects,weather,ctx,view,projection);
    if(timed) gpu_timer->mark(command,1);
    FrameCapture readback(gpu);
    auto pixel_format=(format==SDL_GPU_TEXTUREFORMAT_B8G8R8A8_UNORM || format==SDL_GPU_TEXTUREFORMAT_B8G8R8A8_UNORM_SRGB)
                      ? SDL_PIXELFORMAT_BGRA32 : SDL_PIXELFORMAT_RGBA32;
    if(!pass_capture_directory.empty()) {
        readback.read(command,color.texture,sw,sh,hdr ? SDL_PIXELFORMAT_RGBA64_FLOAT : pixel_format,pass_capture_directory/"scene.bmp");
        readback.read(command,depth,sw,sh,SDL_PIXELFORMAT_UNKNOWN,pass_capture_directory/"depth.f32");
    }
    auto* scene_result=color.texture;
    if(reflections) scene_result=reflections->render(*this,uploads,command,color.texture,reflection,environment,air,water_gpu,entities,view,projection,ctx.time);
    const size_t uploaded_poses=uploads.pending.size();
    const bool submitted=uploads.submit();
    if(temporal) scene_result=temporal->resolve(command,scene_result,entities,wind_sample);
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
            {1.f/sw,1.f/sh,!temporal && (post.value("fxaa",true) || wants_taa)?1.f:0.f,post.value("contrast",1.f)}};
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
    const bool has_ui=show_hud && ui_renderer && !UiAssets(ctx).empty();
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
    const auto submit_begin=SDL_GetTicksNS();
    if(timed) { gpu_timer->mark(command,3); gpu_timer->submit(command); }
    else readback.submit(command);
    submit_ns=SDL_GetTicksNS()-submit_begin;
    if(!capture_path.empty()) { completed_capture=capture_path; capture_path.clear(); }
    if(!pass_capture_directory.empty()) {
        completed_passes={{"event","frame_passes"},{"frame",ctx.frame},{"scaled",sw!=w || sh!=h},{"hdr",hdr},{"ui",has_ui},
                          {"basic_material",shaders->basic},
                          {"draws",draws},{"triangles",triangles},{"scene_width",sw},{"scene_height",sh},
                          {"frustum_culled",culled},{"animation_upload_bytes",uploads.bytes},
                          {"animation_uploaded_poses",uploaded_poses},{"animation_upload_batches",submitted?1:0},
                          {"animation_compute_poses",uploads.compute_poses},
                          {"animation_dispatches",uploads.rigid.dispatches},
                          {"animation_output_bytes",uploads.rigid.output_bytes},
                          {"shadow_triangles",shadow_triangles},{"mirror_triangles",mirror_triangles},
                          {"lod_swaps",lod_swaps},{"taa_frames",temporal?temporal->frames:0}};
        pass_capture_directory.clear();
    }
}
}
