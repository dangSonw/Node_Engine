#pragma once
#include "scene.hpp"
#include <memory>
namespace rt {
struct GpuMesh;
struct RayInstance {
    std::string id;
    const GpuMesh* mesh;
    glm::mat4 world;
};
struct TriangleHit { uint32_t instance,triangle; float distance; };
class VulkanRayQuery {
    struct Impl;
    std::unique_ptr<Impl> impl;
public:
    std::string backend="CPU triangles";
    std::string detail;
    unsigned blas_builds=0,tlas_builds=0,tlas_updates=0;
    explicit VulkanRayQuery(std::string device_name);
    ~VulkanRayQuery();
    bool available() const;
    std::optional<TriangleHit> trace(const std::vector<RayInstance>&,Vec3,Vec3);
};
}
