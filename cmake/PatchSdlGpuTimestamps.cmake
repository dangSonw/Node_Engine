# The pinned SDL GPU API does not expose its active Vulkan command buffer.
# Publish a read-only access function and queue capabilities during device creation.
function(node_engine_patch_sdl_timestamps directory)
  set(path "${directory}/src/gpu/vulkan/SDL_gpu_vulkan.c")
  file(READ "${path}" source)
  set(entry "static SDL_PropertiesID VULKAN_GetDeviceProperties(")
  set(marker "    // Record device name")
  set(helper [=[
static VkCommandBuffer NODE_GetCommandBuffer(SDL_GPUCommandBuffer *command)
{
    return ((VulkanCommandBuffer *)command)->commandBuffer;
}

]=])
  set(install [=[
    {
        Uint32 count = 0;
        renderer->vkGetPhysicalDeviceQueueFamilyProperties(renderer->physicalDevice, &count, NULL);
        VkQueueFamilyProperties *queues = SDL_calloc(count, sizeof(*queues));
        if (queues && renderer->queueFamilyIndex < count) {
            renderer->vkGetPhysicalDeviceQueueFamilyProperties(renderer->physicalDevice, &count, queues);
            SDL_SetNumberProperty(renderer->props, "node.vulkan.timestamp_bits", queues[renderer->queueFamilyIndex].timestampValidBits);
            SDL_SetFloatProperty(renderer->props, "node.vulkan.timestamp_period", renderer->physicalDeviceProperties.properties.limits.timestampPeriod);
            SDL_SetPointerProperty(renderer->props, "node.vulkan.device", renderer->logicalDevice);
            SDL_SetPointerProperty(renderer->props, "node.vulkan.proc", (void *)renderer->vkGetDeviceProcAddr);
            SDL_SetPointerProperty(renderer->props, "node.vulkan.command", (void *)NODE_GetCommandBuffer);
        }
        SDL_free(queues);
    }
]=])
  string(FIND "${source}" "${helper}${entry}" already)
  if(already EQUAL -1)
    file(SHA256 "${path}" actual)
    if(NOT actual STREQUAL "28b42c4286805a6cff952bd698de29659180132ae881eedd3f6bf24d16583361")
      message(FATAL_ERROR "Review SDL Vulkan interop for the installed SDL revision")
    endif()
    string(REPLACE "${entry}" "${helper}${entry}" source "${source}")
    string(REPLACE "${marker}" "${install}\n${marker}" source "${source}")
  endif()
  # SDL logs physical-device information before it creates the logical device.
  # The public property getter runs after SDL_CreateGPUDevice has returned.
  set(getter "    SDL_SetPointerProperty(renderer->props, \"node.vulkan.device\", renderer->logicalDevice);\n    return renderer->props;")
  string(FIND "${source}" "${getter}" installed)
  if(NOT installed EQUAL -1)
    return()
  endif()
  string(REPLACE "    return renderer->props;" "${getter}" source "${source}")
  file(WRITE "${path}.node-timestamps" "${source}")
  file(RENAME "${path}.node-timestamps" "${path}")
endfunction()
