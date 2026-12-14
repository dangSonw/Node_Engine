#pragma once
#include "display.hpp"
#include <chrono>
#include <condition_variable>
#include <mutex>
#include <set>
#include <thread>
#include <utility>

namespace rt {
// One CPU decoder per graphical host. Only owned paths and decoded data cross
// the thread boundary. The renderer never waits for an unfinished model.
class MeshPrefetch {
    std::mutex mutex;
    std::condition_variable wake;
    bool stopping=false;
    std::filesystem::path source_root;
    std::set<std::string> pending, waiting_for_space;
    std::map<std::string,MeshData> ready;
    // Only the render thread touches deferred. A rejected GPU upload keeps
    // the decoded model available for the next cell transition.
    std::map<std::string,MeshData> deferred;
    struct ImageBatch {
        ModelImages sources;
    };
    std::map<std::weak_ptr<const void>,uint64_t,std::owner_less<>> shared_bytes;
    // The worker takes exclusive ownership while decoding. Only a published
    // model may supply image keys and byte charges to the next decode.
    std::unique_ptr<ImageBatch> images;
    uint64_t generation=0, budget=0, bytes=0, peak=0, decode_ns=0;
    std::thread worker;

    static uint64_t mesh_bytes(const MeshData& mesh) {
        const auto storage=[](const auto& items) { return items.capacity()*sizeof(items.front()); };
        uint64_t total=sizeof(mesh)+storage(mesh.vertices)+storage(mesh.indices)+storage(mesh.images)
            +storage(mesh.materials)+storage(mesh.parts)+storage(mesh.deformation);
        for(const auto& part:mesh.parts) total+=storage(part.clusters);
        return total;
    }
    // A surface can span multiple ready meshes or a decode in progress. Credit
    // its bytes only after the last owner drops it, independently of GPU views.
    void reclaim_images() {
        std::erase_if(shared_bytes,[&](const auto& item) {
            if(!item.first.expired()) return false;
            bytes-=item.second;
            return true;
        });
    }
    void decode(ImageDecoders* decoders) {
        for(;;) {
            std::unique_lock lock(mutex);
            wake.wait(lock,[&] { return stopping || !pending.empty(); });
            if(stopping) return;
            const auto current=generation;
            auto key=pending.extract(pending.begin());
            const bool last=pending.empty();
            auto batch=std::move(images);
            try {
                const auto root=source_root;
                lock.unlock();
                if(!last && !batch) batch=std::make_unique<ImageBatch>();
                const auto path=std::filesystem::weakly_canonical(root/std::filesystem::u8path(key.value()));
                const auto start=std::chrono::steady_clock::now();
                auto mesh=LoadGltf(path,decoders,batch ? &batch->sources : nullptr);
                const auto elapsed=std::chrono::steady_clock::now()-start;
                if(mesh.animation) continue;
                auto size=mesh_bytes(mesh);
                decltype(shared_bytes) images_in_mesh;
                for(const auto& image:mesh.images) {
                    if(image.surface)
                        images_in_mesh.emplace(image.surface,image.storage_bytes());
                    else if(image.previous)
                        images_in_mesh.emplace(image.previous,sizeof(ModelImage)+image.previous->encoded.capacity());
                }
                std::lock_guard publish(mutex);
                if(stopping || current!=generation) continue;
                decode_ns+=std::chrono::duration_cast<std::chrono::nanoseconds>(elapsed).count();
                reclaim_images();
                for(const auto& [image,storage]:images_in_mesh)
                    if(!shared_bytes.contains(image)) size+=storage;
                if(size>budget-bytes) {
                    if(size<=budget) waiting_for_space.insert(std::move(key));
                    continue;
                }
                if(!ready.emplace(std::move(key.value()),std::move(mesh)).second) continue;
                shared_bytes.merge(images_in_mesh);
                bytes+=size;
                peak=std::max(peak,bytes);
                if(!last) images=std::move(batch);
            } catch(const std::exception&) {
                // Report errors only if the player enters this cell and the
                // normal synchronous load also fails.
            }
        }
    }
public:
    // Successful staging transfers ownership to the separately budgeted GPU
    // cache. Reuse the released CPU space without waiting for a cell change.
    template<class Upload>
    void stage_one(Upload upload) {
        std::unique_lock lock(mutex,std::try_to_lock);
        if(!lock || ready.empty()) return;
        auto item=ready.extract(ready.begin());
        lock.unlock();
        if(!upload(item.key(),item.mapped())) {
            deferred.insert(std::move(item));
            return;
        }
        const auto released=mesh_bytes(item.mapped());
        item={};
        lock.lock();
        bytes-=released;
        reclaim_images();
        if(!waiting_for_space.empty()) {
            pending.merge(waiting_for_space);
            wake.notify_one();
        }
    }

    ~MeshPrefetch() {
        if(!worker.joinable()) return;
        {
            std::lock_guard lock(mutex);
            stopping=true;
        }
        wake.notify_one();
        worker.join();
    }

    // Retire a whole batch at once, including an in-flight decode. Old scene
    // work can finish but cannot publish into the new scene's batch.
    std::map<std::string,MeshData> finish(uint64_t& decoded_bytes,uint64_t* worker_ns=nullptr) {
        std::unique_ptr<ImageBatch> retired;
        std::lock_guard lock(mutex);
        ++generation;
        pending.clear();
        waiting_for_space.clear();
        shared_bytes.clear();
        retired=std::move(images);
        decoded_bytes=std::exchange(peak,0);
        bytes=0;
        if(worker_ns) *worker_ns=decode_ns;
        decode_ns=0;
        ready.merge(deferred);
        return std::exchange(ready,{});
    }
    size_t schedule(const std::filesystem::path& root,std::set<std::string> keys,uint64_t limit,
                    const std::shared_ptr<ImageDecoders>& decoders={}) {
        if(keys.empty() || !limit) return 0;
        if(!worker.joinable()) {
            try {
                worker=std::thread([this,decoders] {
                    decode(decoders.get());
                    SDL_CleanupTLS();
                });
            } catch(const std::system_error&) {
                return 0; // Thread creation is optional.
            }
        }
        while(keys.size()>128) keys.erase(std::prev(keys.end()));
        std::lock_guard lock(mutex);
        source_root=root;
        budget=limit;
        pending=std::move(keys);
        wake.notify_one();
        return pending.size();
    }
};
}
