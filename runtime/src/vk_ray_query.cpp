#define VK_NO_PROTOTYPES
#include <vulkan/vulkan_core.h>
#include <SDL3/SDL_vulkan.h>
#include "vk_ray_query.hpp"
#include "display.hpp"
#include "app_paths.hpp"
#include <bit>
#include <cstring>
#include <fstream>

namespace rt {
namespace {
void checked(VkResult r,const char* operation) {
    if(r!=VK_SUCCESS) throw std::runtime_error(std::string(operation)+" failed ("+std::to_string(r)+")");
}
#define DEVICE_COMMANDS(X) \
 X(DestroyDevice) X(GetDeviceQueue) X(DeviceWaitIdle) X(CreateBuffer) X(DestroyBuffer) \
 X(GetBufferMemoryRequirements) X(AllocateMemory) X(FreeMemory) X(BindBufferMemory) X(MapMemory) X(UnmapMemory) \
 X(GetBufferDeviceAddress) X(CreateCommandPool) X(DestroyCommandPool) X(AllocateCommandBuffers) \
 X(ResetCommandBuffer) X(BeginCommandBuffer) X(EndCommandBuffer) X(QueueSubmit) X(QueueWaitIdle) \
 X(CreateAccelerationStructureKHR) X(DestroyAccelerationStructureKHR) X(GetAccelerationStructureDeviceAddressKHR) \
 X(GetAccelerationStructureBuildSizesKHR) X(CmdBuildAccelerationStructuresKHR) X(CmdPipelineBarrier) \
 X(CreateDescriptorSetLayout) X(DestroyDescriptorSetLayout) X(CreateDescriptorPool) X(DestroyDescriptorPool) \
 X(AllocateDescriptorSets) X(UpdateDescriptorSets) X(CreatePipelineLayout) X(DestroyPipelineLayout) \
 X(CreateShaderModule) X(DestroyShaderModule) X(CreateComputePipelines) X(DestroyPipeline) X(CmdBindPipeline) \
 X(CmdBindDescriptorSets) X(CmdPushConstants) X(CmdDispatch)
}
struct VulkanRayQuery::Impl {
    VkInstance instance{};
    VkPhysicalDevice physical{};
    VkDevice device{};
    VkQueue queue{};
    VkCommandPool pool{};
    VkCommandBuffer cmd{};
    VkDescriptorSetLayout set_layout{};
    VkDescriptorPool descriptors{};
    VkDescriptorSet set{};
    VkPipelineLayout layout{};
    VkPipeline pipeline{};
    VkPhysicalDeviceMemoryProperties memory{};
    uint32_t scratch_alignment=256;
    PFN_vkDestroyInstance destroy_instance{};
#define DECLARE(n) PFN_vk##n n{};
    DEVICE_COMMANDS(DECLARE)
#undef DECLARE
    struct Buffer {
        Impl* owner;
        VkBuffer buffer{};
        VkDeviceMemory memory{};
        VkDeviceAddress address{};
        void* mapped=nullptr;
        explicit Buffer(Impl& o):owner(&o){}
        ~Buffer() {
            if(mapped) owner->UnmapMemory(owner->device,memory);
            if(buffer) owner->DestroyBuffer(owner->device,buffer,nullptr);
            if(memory) owner->FreeMemory(owner->device,memory,nullptr);
        }
    };
    struct Acceleration {
        Impl* owner;
        std::unique_ptr<Buffer> storage;
        VkAccelerationStructureKHR handle{};
        VkDeviceAddress address{};
        explicit Acceleration(Impl& o):owner(&o){}
        ~Acceleration(){if(handle) owner->DestroyAccelerationStructureKHR(owner->device,handle,nullptr);}
    };
    std::map<const GpuMesh*,std::unique_ptr<Acceleration>> meshes;
    std::unique_ptr<Acceleration> top;
    std::unique_ptr<Buffer> result;
    std::vector<VkAccelerationStructureInstanceKHR> previous;

    ~Impl() {
        if(device) {
            if(DeviceWaitIdle) DeviceWaitIdle(device);
            top.reset();meshes.clear();result.reset();
            if(pipeline) DestroyPipeline(device,pipeline,nullptr);
            if(layout) DestroyPipelineLayout(device,layout,nullptr);
            if(descriptors) DestroyDescriptorPool(device,descriptors,nullptr);
            if(set_layout) DestroyDescriptorSetLayout(device,set_layout,nullptr);
            if(pool) DestroyCommandPool(device,pool,nullptr);
            if(DestroyDevice) DestroyDevice(device,nullptr);
        }
        if(instance && destroy_instance) destroy_instance(instance,nullptr);
    }
    void initialize(const std::string& device_name) {
        auto proc=reinterpret_cast<PFN_vkGetInstanceProcAddr>(SDL_Vulkan_GetVkGetInstanceProcAddr());
        if(!proc) throw std::runtime_error("Vulkan loader unavailable");
        auto create=reinterpret_cast<PFN_vkCreateInstance>(proc(nullptr,"vkCreateInstance"));
        if(!create) throw std::runtime_error("Missing vkCreateInstance");
        VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
        app.pApplicationName="NodeEngine ray queries";app.apiVersion=VK_API_VERSION_1_2;
        VkInstanceCreateInfo instance_info{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};instance_info.pApplicationInfo=&app;
        checked(create(&instance_info,nullptr,&instance),"vkCreateInstance");
#define INSTANCE(n) auto n=reinterpret_cast<PFN_vk##n>(proc(instance,"vk" #n)); if(!n) throw std::runtime_error("Missing vk" #n)
        destroy_instance=reinterpret_cast<PFN_vkDestroyInstance>(proc(instance,"vkDestroyInstance"));
        INSTANCE(EnumeratePhysicalDevices); INSTANCE(GetPhysicalDeviceProperties); INSTANCE(GetPhysicalDeviceFeatures2);
        INSTANCE(EnumerateDeviceExtensionProperties); INSTANCE(GetPhysicalDeviceMemoryProperties);
        INSTANCE(GetPhysicalDeviceQueueFamilyProperties); INSTANCE(CreateDevice); INSTANCE(GetDeviceProcAddr);
        INSTANCE(GetPhysicalDeviceProperties2);
#undef INSTANCE
        uint32_t count=0;checked(EnumeratePhysicalDevices(instance,&count,nullptr),"Enumerate GPUs");
        std::vector<VkPhysicalDevice> devices(count);checked(EnumeratePhysicalDevices(instance,&count,devices.data()),"Enumerate GPUs");
        for(auto p:devices) {
            VkPhysicalDeviceProperties props;GetPhysicalDeviceProperties(p,&props);
            if(device_name==props.deviceName) {physical=p;break;}
        }
        if(!physical) throw std::runtime_error("No matching Vulkan device for "+device_name);
        const char* extensions[]={VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME,VK_KHR_RAY_QUERY_EXTENSION_NAME,
                                  VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME};
        checked(EnumerateDeviceExtensionProperties(physical,nullptr,&count,nullptr),"Enumerate extensions");
        std::vector<VkExtensionProperties> supported(count);
        checked(EnumerateDeviceExtensionProperties(physical,nullptr,&count,supported.data()),"Enumerate extensions");
        for(auto* ext:extensions)
            if(std::none_of(supported.begin(),supported.end(),[&](const auto& p){return std::strcmp(p.extensionName,ext)==0;}))
                throw std::runtime_error(device_name+" lacks "+ext);
        VkPhysicalDeviceRayQueryFeaturesKHR ray{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_QUERY_FEATURES_KHR};
        VkPhysicalDeviceAccelerationStructureFeaturesKHR accel{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR,&ray};
        VkPhysicalDeviceBufferDeviceAddressFeatures address{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_BUFFER_DEVICE_ADDRESS_FEATURES,&accel};
        VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,&address};
        GetPhysicalDeviceFeatures2(physical,&features);
        if(!ray.rayQuery || !accel.accelerationStructure || !address.bufferDeviceAddress)
            throw std::runtime_error("Device has no enabled ray-query feature set");
        GetPhysicalDeviceQueueFamilyProperties(physical,&count,nullptr);
        std::vector<VkQueueFamilyProperties> families(count);GetPhysicalDeviceQueueFamilyProperties(physical,&count,families.data());
        auto f=std::find_if(families.begin(),families.end(),[](auto p){return p.queueCount && (p.queueFlags&VK_QUEUE_COMPUTE_BIT);});
        if(f==families.end()) throw std::runtime_error("No compute queue");
        uint32_t family=uint32_t(f-families.begin());
        float priority=1;VkDeviceQueueCreateInfo q{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        q.queueFamilyIndex=family;q.queueCount=1;q.pQueuePriorities=&priority;
        VkDeviceCreateInfo info{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,&address};
        info.queueCreateInfoCount=1;info.pQueueCreateInfos=&q;info.enabledExtensionCount=3;info.ppEnabledExtensionNames=extensions;
        checked(CreateDevice(physical,&info,nullptr,&device),"vkCreateDevice");
#define LOAD(n) n=reinterpret_cast<PFN_vk##n>(GetDeviceProcAddr(device,"vk" #n)); if(!n) throw std::runtime_error("Missing vk" #n);
        DEVICE_COMMANDS(LOAD)
#undef LOAD
        GetDeviceQueue(device,family,0,&queue);GetPhysicalDeviceMemoryProperties(physical,&memory);
        VkPhysicalDeviceAccelerationStructurePropertiesKHR properties{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_PROPERTIES_KHR};
        VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,&properties};
        GetPhysicalDeviceProperties2(physical,&props);scratch_alignment=properties.minAccelerationStructureScratchOffsetAlignment;
        VkCommandPoolCreateInfo pool_info{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
        pool_info.queueFamilyIndex=family;pool_info.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        checked(CreateCommandPool(device,&pool_info,nullptr,&pool),"Create ray command pool");
        VkCommandBufferAllocateInfo alloc{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
        alloc.commandPool=pool;alloc.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;alloc.commandBufferCount=1;
        checked(AllocateCommandBuffers(device,&alloc,&cmd),"Allocate ray command");
        VkDescriptorSetLayoutBinding bindings[]={{0,VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr},
                                                 {1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr}};
        VkDescriptorSetLayoutCreateInfo si{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        si.bindingCount=2;si.pBindings=bindings;checked(CreateDescriptorSetLayout(device,&si,nullptr,&set_layout),"Ray set layout");
        VkDescriptorPoolSize sizes[]={{VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR,1},{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1}};
        VkDescriptorPoolCreateInfo pi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};pi.maxSets=1;pi.poolSizeCount=2;pi.pPoolSizes=sizes;
        checked(CreateDescriptorPool(device,&pi,nullptr,&descriptors),"Ray descriptor pool");
        VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};ai.descriptorPool=descriptors;ai.descriptorSetCount=1;ai.pSetLayouts=&set_layout;
        checked(AllocateDescriptorSets(device,&ai,&set),"Allocate ray set");
        VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT,0,32};
        VkPipelineLayoutCreateInfo li{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};li.setLayoutCount=1;li.pSetLayouts=&set_layout;
        li.pushConstantRangeCount=1;li.pPushConstantRanges=&range;checked(CreatePipelineLayout(device,&li,nullptr,&layout),"Ray pipeline layout");
        std::ifstream shader(RuntimeDataRoot()/"shaders"/"RayQuery.comp.spv",std::ios::binary|std::ios::ate);
        const auto bytes=shader.tellg();
        if(bytes<=0 || bytes%4) throw std::runtime_error("Cannot load ray-query shader");
        std::vector<uint32_t> code(size_t(bytes)/4);shader.seekg(0);
        if(!shader.read(reinterpret_cast<char*>(code.data()),bytes)) throw std::runtime_error("Incomplete ray shader");
        VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};mi.codeSize=size_t(bytes);mi.pCode=code.data();
        VkShaderModule module{};checked(CreateShaderModule(device,&mi,nullptr,&module),"Create ray shader");
        VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};ci.layout=layout;
        ci.stage={VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};ci.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;ci.stage.module=module;ci.stage.pName="main";
        auto status=CreateComputePipelines(device,VK_NULL_HANDLE,1,&ci,nullptr,&pipeline);DestroyShaderModule(device,module,nullptr);
        checked(status,"Create ray-query pipeline");
        result=buffer(16,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,true);
    }
    std::unique_ptr<Buffer> buffer(VkDeviceSize bytes,VkBufferUsageFlags usage,bool host,const void* data=nullptr) {
        auto b=std::make_unique<Buffer>(*this);
        VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};info.size=bytes;info.usage=usage|VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT;
        checked(CreateBuffer(device,&info,nullptr,&b->buffer),"Create ray buffer");
        VkMemoryRequirements req;GetBufferMemoryRequirements(device,b->buffer,&req);
        VkMemoryPropertyFlags need=host?VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT:VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT;
        uint32_t index=0;
        while(index<memory.memoryTypeCount && (!(req.memoryTypeBits&(1u<<index)) || (memory.memoryTypes[index].propertyFlags&need)!=need)) ++index;
        if(index==memory.memoryTypeCount) throw std::runtime_error("Cannot allocate suitable ray-tracing memory");
        VkMemoryAllocateFlagsInfo flags{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO};flags.flags=VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT;
        VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,&flags};ai.allocationSize=req.size;ai.memoryTypeIndex=index;
        checked(AllocateMemory(device,&ai,nullptr,&b->memory),"Allocate ray buffer");
        checked(BindBufferMemory(device,b->buffer,b->memory,0),"Bind ray buffer");
        if(host) {
            checked(MapMemory(device,b->memory,0,VK_WHOLE_SIZE,0,&b->mapped),"Map ray buffer");
            if(data) std::memcpy(b->mapped,data,size_t(bytes));
        }
        VkBufferDeviceAddressInfo di{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};di.buffer=b->buffer;b->address=GetBufferDeviceAddress(device,&di);
        return b;
    }
    void begin(){
        checked(ResetCommandBuffer(cmd,0),"Reset ray command");
        VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};bi.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        checked(BeginCommandBuffer(cmd,&bi),"Begin ray command");
    }
    void finish(){
        checked(EndCommandBuffer(cmd),"End ray command");
        VkSubmitInfo s{VK_STRUCTURE_TYPE_SUBMIT_INFO};s.commandBufferCount=1;s.pCommandBuffers=&cmd;
        checked(QueueSubmit(queue,1,&s,VK_NULL_HANDLE),"Submit ray command");checked(QueueWaitIdle(queue),"Wait for ray result");
    }
    void build(std::unique_ptr<Acceleration>& as,VkAccelerationStructureGeometryKHR geometry,uint32_t count,bool top_level,bool update) {
        VkAccelerationStructureBuildGeometryInfoKHR b{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR};
        b.type=top_level?VK_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL_KHR:VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR;
        b.flags=VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR|(top_level?VK_BUILD_ACCELERATION_STRUCTURE_ALLOW_UPDATE_BIT_KHR:0);
        b.geometryCount=1;b.pGeometries=&geometry;b.mode=update?VK_BUILD_ACCELERATION_STRUCTURE_MODE_UPDATE_KHR:VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR;
        VkAccelerationStructureBuildSizesInfoKHR sizes{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR};
        GetAccelerationStructureBuildSizesKHR(device,VK_ACCELERATION_STRUCTURE_BUILD_TYPE_DEVICE_KHR,&b,&count,&sizes);
        if(!update){
            as=std::make_unique<Acceleration>(*this);
            as->storage=buffer(sizes.accelerationStructureSize,VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR,false);
            VkAccelerationStructureCreateInfoKHR ci{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
            ci.buffer=as->storage->buffer;ci.size=sizes.accelerationStructureSize;ci.type=b.type;
            checked(CreateAccelerationStructureKHR(device,&ci,nullptr,&as->handle),"Create acceleration structure");
        }
        auto scratch=buffer((update?sizes.updateScratchSize:sizes.buildScratchSize)+scratch_alignment,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,false);
        b.scratchData.deviceAddress=(scratch->address+scratch_alignment-1)&~(VkDeviceAddress(scratch_alignment)-1);
        b.dstAccelerationStructure=as->handle;b.srcAccelerationStructure=update?as->handle:VK_NULL_HANDLE;
        VkAccelerationStructureBuildRangeInfoKHR range{count,0,0,0};const auto* r=&range;
        begin();CmdBuildAccelerationStructuresKHR(cmd,1,&b,&r);
        VkMemoryBarrier visible{VK_STRUCTURE_TYPE_MEMORY_BARRIER};visible.srcAccessMask=VK_ACCESS_ACCELERATION_STRUCTURE_WRITE_BIT_KHR;
        visible.dstAccessMask=VK_ACCESS_ACCELERATION_STRUCTURE_READ_BIT_KHR;
        CmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,
            VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR|VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,1,&visible,0,nullptr,0,nullptr);
        finish();
        VkAccelerationStructureDeviceAddressInfoKHR address{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_DEVICE_ADDRESS_INFO_KHR};
        address.accelerationStructure=as->handle;as->address=GetAccelerationStructureDeviceAddressKHR(device,&address);
    }
    VkDeviceAddress bottom(const GpuMesh* mesh,VulkanRayQuery& stats){
        auto& blas=meshes[mesh];if(blas)return blas->address;
        constexpr auto usage=VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR;
        auto positions=buffer(mesh->pick_positions.size()*sizeof(glm::vec3),usage,true,mesh->pick_positions.data());
        auto indices=buffer(mesh->pick_indices.size()*sizeof(uint32_t),usage,true,mesh->pick_indices.data());
        VkAccelerationStructureGeometryKHR geo{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR};
        geo.geometryType=VK_GEOMETRY_TYPE_TRIANGLES_KHR;geo.flags=VK_GEOMETRY_OPAQUE_BIT_KHR;
        auto& tri=geo.geometry.triangles;tri.sType=VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_TRIANGLES_DATA_KHR;
        tri.vertexFormat=VK_FORMAT_R32G32B32_SFLOAT;tri.vertexData.deviceAddress=positions->address;
        tri.vertexStride=sizeof(glm::vec3);tri.maxVertex=uint32_t(mesh->pick_positions.size()-1);
        tri.indexType=VK_INDEX_TYPE_UINT32;tri.indexData.deviceAddress=indices->address;
        build(blas,geo,uint32_t(mesh->pick_indices.size()/3),false,false);++stats.blas_builds;
        return blas->address;
    }
    std::optional<TriangleHit> trace(const std::vector<RayInstance>& scene,Vec3 origin,Vec3 direction,VulkanRayQuery& stats){
        if(scene.empty()) return {};
        std::vector<VkAccelerationStructureInstanceKHR> instances(scene.size());
        for(size_t i=0;i<scene.size();++i){
            auto& dst=instances[i];const auto& src=scene[i];
            for(int r=0;r<3;++r) for(int c=0;c<4;++c) dst.transform.matrix[r][c]=src.world[c][r];
            dst.instanceCustomIndex=uint32_t(i);dst.mask=255;
            dst.flags=VK_GEOMETRY_INSTANCE_TRIANGLE_FACING_CULL_DISABLE_BIT_KHR;
            dst.accelerationStructureReference=bottom(src.mesh,stats);
        }
        if(previous.size()!=instances.size() || std::memcmp(previous.data(),instances.data(),instances.size()*sizeof(instances[0]))!=0){
            bool update=top && previous.size()==instances.size();
            auto input=buffer(instances.size()*sizeof(instances[0]),VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,true,instances.data());
            VkAccelerationStructureGeometryKHR geo{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR};geo.geometryType=VK_GEOMETRY_TYPE_INSTANCES_KHR;
            geo.geometry.instances.sType=VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_INSTANCES_DATA_KHR;
            geo.geometry.instances.data.deviceAddress=input->address;
            build(top,geo,uint32_t(instances.size()),true,update);
            if(update) ++stats.tlas_updates;else ++stats.tlas_builds;
            previous=instances;
        }
        VkWriteDescriptorSetAccelerationStructureKHR a{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET_ACCELERATION_STRUCTURE_KHR};
        a.accelerationStructureCount=1;a.pAccelerationStructures=&top->handle;
        VkDescriptorBufferInfo result_info{result->buffer,0,16};
        VkWriteDescriptorSet writes[2]{};
        writes[0].sType=writes[1].sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
        writes[0].dstSet=writes[1].dstSet=set;writes[0].descriptorCount=writes[1].descriptorCount=1;
        writes[0].pNext=&a;writes[0].descriptorType=VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR;
        writes[1].descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;writes[1].dstBinding=1;writes[1].pBufferInfo=&result_info;
        UpdateDescriptorSets(device,2,writes,0,nullptr);
        glm::vec4 ray[]={glm::vec4(origin,0),glm::vec4(direction,0)};
        begin();CmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,pipeline);
        CmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,layout,0,1,&set,0,nullptr);
        CmdPushConstants(cmd,layout,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(ray),ray);
        CmdDispatch(cmd,1,1,1);
        VkMemoryBarrier host{VK_STRUCTURE_TYPE_MEMORY_BARRIER};host.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;host.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        CmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&host,0,nullptr,0,nullptr);
        finish();
        auto* out=static_cast<const uint32_t*>(result->mapped);
        if(!out[0])return {};
        return TriangleHit{out[1],out[2],std::bit_cast<float>(out[3])};
    }
};
VulkanRayQuery::VulkanRayQuery(std::string name) {
    try {
        impl=std::make_unique<Impl>();impl->initialize(name);backend="Vulkan ray query";detail=name;
    }catch(const std::exception& e){detail=e.what();impl.reset();}
}
VulkanRayQuery::~VulkanRayQuery()=default;
bool VulkanRayQuery::available() const{return bool(impl);}
std::optional<TriangleHit> VulkanRayQuery::trace(const std::vector<RayInstance>& scene,Vec3 o,Vec3 d) {
    try{return impl->trace(scene,o,d,*this);}
    catch(const std::exception& e){detail=e.what();impl.reset();backend="CPU triangles";return {};}
}
}
