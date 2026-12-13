#include "display.hpp"
#include "app_paths.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace rt {
namespace {
static_assert(sizeof(RigidVertex)==40 && sizeof(Vertex)==52 && sizeof(SkinInfluence)==8);

// The Vulkan backend uses 4 KiB uniform blocks. Larger rigs keep the
// header in the uniform block and read all transforms from a second buffer.
constexpr uint32_t uniform_joints=85;
struct Palette {
    glm::uvec4 header;
    glm::mat3x4 matrices[uniform_joints];
};
static_assert(sizeof(Palette)==4096 && offsetof(Palette,matrices)==16);

SDL_GPUComputePipeline* load_skinning(SDL_GPUDevice* gpu,const char* filename,bool storage) {
    const auto path=(RuntimeDataRoot()/"shaders"/filename).u8string();
    SDL_GPUComputePipelineCreateInfo info{};
    auto* bytes=SDL_LoadFile(reinterpret_cast<const char*>(path.c_str()),&info.code_size);
    if(!bytes) return nullptr;
    info.code=static_cast<const Uint8*>(bytes);
    info.entrypoint="main";
    info.format=SDL_GPU_SHADERFORMAT_SPIRV;
    info.num_readonly_storage_buffers=storage?2:1;
    info.num_readwrite_storage_buffers=1;
    info.num_uniform_buffers=1;
    info.threadcount_x=64;
    info.threadcount_y=info.threadcount_z=1;
    auto* result=SDL_CreateGPUComputePipeline(gpu,&info);
    SDL_free(bytes);
    return result;
}

// The high byte holds the count. The low 24 bits fit all 500,000 * 16
// influences allowed per mesh. A zero count is the original rigid layout.
constexpr uint32_t offset_mask=0x00ffffffu;
uint32_t skin_binding(std::vector<SkinInfluence>& table,std::span<const SkinInfluence> weights) {
    if(weights.size()==1 && weights.front().weight==1.f) return weights.front().joint;
    const auto count=uint32_t(weights.size());
    // Expanded triangle corners often share the preceding weights.
    const auto same=[](const auto& a,const auto& b){return a.joint==b.joint && a.weight==b.weight;};
    if(table.size()<count || !std::equal(weights.begin(),weights.end(),table.end()-count,same))
        table.insert(table.end(),weights.begin(),weights.end());
    return (count<<24) | uint32_t(table.size()-count);
}

glm::vec3 sort_position(const RigidPoint& point,const glm::mat4* const* matrices,
                        const std::vector<SkinInfluence>& weights) {
    const glm::vec4 position(point.position,1);
    const uint32_t count=point.binding>>24;
    if(!count) return glm::vec3(*matrices[point.binding]*position);
    const auto offset=point.binding&offset_mask;
    glm::vec4 total(0);
    float sum=0;
    for(uint32_t i=0;i<count;++i) {
        const auto& weight=weights[offset+i];
        total+=weight.weight*(*matrices[weight.joint]*position);
        sum+=weight.weight;
    }
    total/=sum;
    for(int i=0;i<4;++i)
        if(!std::isfinite(total[i])) throw std::runtime_error("Non-finite animation value");
    return glm::vec3(total);
}
}

std::vector<uint32_t> Display::prepare_animation(GpuMesh& result,const MeshData& mesh) {
    // The convex hull of the transformed nonzero influences bounds each skin.
    // Use the same compact joint indices for visibility and the GPU palette.
    std::map<std::pair<int,size_t>,uint32_t> slots;
    std::vector<SkinInfluence> table;
    std::vector<uint32_t> bindings;
    bindings.reserve(mesh.vertices.size());
    bool needs_weights=false;
    for(const auto& part:mesh.parts) {
        for(size_t i=part.first;i<part.first+part.count;++i) {
            const auto& v=mesh.deformation[i];
            auto include=[&](size_t joint) {
                auto [it,inserted]=slots.try_emplace({part.skin,joint},uint32_t(slots.size()));
                if(inserted) result.joint_bounds.push_back({part.skin,joint,{}});
                result.joint_bounds[it->second].bounds.include(v.position);
                return it->second;
            };
            if(part.skin<0) {
                bindings.push_back(include(part.node));
                continue;
            }
            std::array<SkinInfluence,16> weights;
            size_t count=0;
            for(size_t j=0;j<v.count;++j) {
                const auto& influence=v.weights[j];
                if(influence.weight==0) continue;
                weights[count++]={include(influence.joint),influence.weight};
            }
            needs_weights |= count!=1 || weights[0].weight!=1.f;
            bindings.push_back(skin_binding(table,{weights.data(),count}));
        }
    }
    const bool storage=slots.size()>uniform_joints;
    auto& kernel=storage ? storage_skin : (needs_weights ? weighted_skin : rigid_skin);
    if(!kernel.pipeline && !kernel.unavailable) {
        const char* shader=storage ? "StorageSkin.comp.spv" :
                           (needs_weights ? "WeightedSkin.comp.spv" : "RigidSkin.comp.spv");
        kernel.pipeline=load_skinning(gpu,shader,storage);
        kernel.unavailable=!kernel.pipeline;
    }
    if(!kernel.pipeline) {
        // Release the candidate GPU layout before copying the CPU fallback.
        std::vector<SkinInfluence>().swap(table);
        std::vector<uint32_t>().swap(bindings);
        result.vertices=mesh.vertices;
        result.deformation=mesh.deformation;
        return {};
    }
    result.skin_pipeline=kernel.pipeline;
    result.compute_vertex_count=uint32_t(bindings.size());
    result.influences=std::move(table);
    // Sort centers need positions and joints only. Deduplicate nearby corners
    // within each part, bounding preprocessing time even on large triangle lists.
    auto& points=result.sort_points;
    for(const auto& part:mesh.parts) {
        const auto start=points.size();
        for(size_t i=part.first;i<part.first+part.count;++i) {
            const RigidPoint point{mesh.deformation[i].position,bindings[i]};
            auto first=points.end()-std::min<size_t>(8,points.size()-start);
            if(std::find(first,points.end(),point)==points.end()) points.push_back(point);
        }
        result.sort_ends.push_back(uint32_t(points.size()));
    }
    points.shrink_to_fit();
    return bindings;
}

namespace {
std::shared_ptr<SkinBuffer> skin_buffer(GpuMesh& mesh,uint32_t capacity,uint32_t stride,uint32_t palette_bytes) {
    auto& spares=mesh.spare_skins;
    auto found=std::find_if(spares.begin(),spares.end(),[&](const auto& b){return b->capacity==capacity;});
    if(found!=spares.end()) {
        std::iter_swap(found,spares.end()-1);
        auto group=std::move(spares.back());
        spares.pop_back();
        return group;
    }
    auto group=std::make_shared<SkinBuffer>();
    group->gpu=mesh.gpu;
    group->capacity=capacity;
    SDL_GPUBufferCreateInfo info{SDL_GPU_BUFFERUSAGE_VERTEX|SDL_GPU_BUFFERUSAGE_COMPUTE_STORAGE_WRITE|
                                 SDL_GPU_BUFFERUSAGE_GRAPHICS_STORAGE_READ,capacity*stride,0};
    group->vertex=SDL_CreateGPUBuffer(mesh.gpu,&info);
    if(!group->vertex) throw std::runtime_error(SDL_GetError());
    if(palette_bytes) {
        SDL_GPUBufferCreateInfo storage{SDL_GPU_BUFFERUSAGE_COMPUTE_STORAGE_READ,palette_bytes,0};
        group->palette=SDL_CreateGPUBuffer(mesh.gpu,&storage);
        if(!group->palette) throw std::runtime_error(SDL_GetError());
        SDL_GPUTransferBufferCreateInfo upload{SDL_GPU_TRANSFERBUFFERUSAGE_UPLOAD,palette_bytes,0};
        group->transfer=SDL_CreateGPUTransferBuffer(mesh.gpu,&upload);
        if(!group->transfer) throw std::runtime_error(SDL_GetError());
    }
    return group;
}

void pack_pose(GpuDeformation& item,glm::mat3x4* packed,const glm::mat4** matrices) {
    // Keep the original matrices for CPU sort math. The shader consumes xyz
    // only, so pack the first three rows (including translation) as float4s.
    const auto& mesh=*item.mesh;
    const auto& pose=item.pose;
    for(size_t i=0;i<mesh.joint_bounds.size();++i) {
        const auto& joint=mesh.joint_bounds[i];
        const auto& matrix=joint.skin<0 ? pose.nodes.at(joint.joint_or_node)
                                       : pose.skins.at(joint.skin).at(joint.joint_or_node);
        matrices[i]=&matrix;
        packed[i]=glm::transpose(glm::mat4x3(matrix));
    }
    // Depth ordering needs exact part centers, including on transparent
    // overrides. Read the immutable bindings instead of reading the GPU back.
    size_t point=0;
    for(size_t part=0;part<item.parts.size();++part) {
        PoseBounds box;
        for(;point<mesh.sort_ends[part];++point)
            box.include(sort_position(mesh.sort_points[point],matrices,mesh.influences));
        item.parts[part].center=(box.minimum+box.maximum)*.5f;
    }
}

void upload_palette(SDL_GPUCommandBuffer* command,const SkinBuffer& group,
                    std::span<GpuDeformation*> poses,uint32_t size,const glm::mat4** matrices) {
    auto* memory=SDL_MapGPUTransferBuffer(group.gpu,group.transfer,true);
    if(!memory) throw std::runtime_error(SDL_GetError());
    auto* packed=static_cast<glm::mat3x4*>(memory);
    try {
        for(auto* pose:poses) {
            pack_pose(*pose,packed,matrices);
            packed+=pose->mesh->joint_bounds.size();
        }
    } catch(...) {
        SDL_UnmapGPUTransferBuffer(group.gpu,group.transfer);
        throw;
    }
    SDL_UnmapGPUTransferBuffer(group.gpu,group.transfer);
    auto* copy=SDL_BeginGPUCopyPass(command);
    if(!copy) throw std::runtime_error(SDL_GetError());
    SDL_GPUTransferBufferLocation source{group.transfer,0};
    SDL_GPUBufferRegion destination{group.palette,0,size};
    SDL_UploadToGPUBuffer(copy,&source,&destination,true);
    SDL_EndGPUCopyPass(copy);
}
}

void RigidPass::record(SDL_GPUCommandBuffer* command,std::span<GpuDeformation*> poses) {
    auto& mesh=*poses.front()->mesh;
    const uint32_t stride=mesh.compute_vertex_count*sizeof(Vertex);
    const uint32_t joints=uint32_t(mesh.joint_bounds.size());
    const uint32_t pose_bytes=joints*sizeof(glm::mat3x4);
    const bool storage=joints>uniform_joints;
    // Bound both buffers, allowing at least one complete pose per dispatch.
    constexpr uint32_t batch_bytes=256u*1024u;
    const uint32_t max_poses=storage ? std::max(1u,batch_bytes/std::max(stride,pose_bytes)) :
                             std::min(uniform_joints/joints,std::max(1u,batch_bytes/stride));
    const glm::mat4* small[uniform_joints];
    std::vector<const glm::mat4*> large;
    if(storage) large.resize(joints);
    Palette palette;
    const auto weight_offset=uint32_t(mesh.compute_vertex_count*sizeof(RigidVertex));
    palette.header={mesh.compute_vertex_count/3,joints,weight_offset,0};

    while(!poses.empty()) {
        const auto count=std::min(uint32_t(poses.size()),max_poses);
        const auto size=count*pose_bytes;
        auto group=skin_buffer(mesh,count,stride,storage?size:0);
        if(storage) upload_palette(command,*group,poses.first(count),size,large.data());
        else for(uint32_t i=0;i<count;++i) pack_pose(*poses[i],palette.matrices+i*joints,small);

        // Cycle the output before the camera, shadow or mirror binds it.
        SDL_GPUStorageBufferReadWriteBinding target{};
        target.buffer=group->vertex;
        target.cycle=true;
        auto* pass=SDL_BeginGPUComputePass(command,nullptr,0,&target,1);
        if(!pass) throw std::runtime_error(SDL_GetError());
        SDL_BindGPUComputePipeline(pass,mesh.skin_pipeline);
        SDL_GPUBuffer* inputs[]={mesh.vertex,group->palette};
        SDL_BindGPUComputeStorageBuffers(pass,0,inputs,storage?2:1);
        SDL_PushGPUComputeUniformData(command,0,&palette,sizeof(palette.header)+(storage?0:size));
        SDL_DispatchGPUCompute(pass,(palette.header.x+63)/64,count,1);
        SDL_EndGPUComputePass(pass);
        for(uint32_t i=0;i<count;++i) {
            poses[i]->group=group;
            poses[i]->offset=i*stride;
        }
        poses=poses.subspan(count);
        output_bytes+=count*stride;
        bytes+=sizeof(palette.header)+size;
        ++dispatches;
    }
}
}
