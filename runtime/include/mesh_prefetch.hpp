#pragma once
#include "display.hpp"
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
    std::set<std::string> pending;
    std::map<std::string,MeshData> ready;
    // Only the render thread touches deferred. A rejected GPU upload keeps
    // the decoded model available for the next cell transition.
    std::map<std::string,MeshData> deferred;
    struct ImageBatch {
        ModelImages sources;
        std::set<std::weak_ptr<const void>,std::owner_less<>> charged;
    };
    // The worker takes exclusive ownership while decoding. Only a published
    // model may supply image keys and byte charges to the next decode.
    std::unique_ptr<ImageBatch> images;
    uint64_t generation=0, budget=0, bytes=0;
    std::thread worker;

    static uint64_t footprint(const MeshData& mesh,ImageBatch* batch) {
        const auto storage=[](const auto& items) { return items.capacity()*sizeof(items.front()); };
        uint64_t total=sizeof(mesh)+storage(mesh.vertices)+storage(mesh.indices)+storage(mesh.images)
            +storage(mesh.materials)+storage(mesh.parts)+storage(mesh.deformation);
        for(const auto& image:mesh.images) {
            if(image.surface) {
                if(!batch || batch->charged.emplace(image.surface).second) total+=image.storage_bytes();
            } else if(image.previous && (!batch || batch->charged.emplace(image.previous).second)) {
                // Staging may have released the pixels. A missing GPU view
                // then needs the encoded source even after this batch ends.
                total+=sizeof(ModelImage)+image.previous->encoded.capacity();
            }
        }
        for(const auto& part:mesh.parts) total+=storage(part.clusters);
        return total;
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
                auto mesh=LoadGltf(path,decoders,batch ? &batch->sources : nullptr);
                if(mesh.animation) continue;
                const auto size=footprint(mesh,batch.get());
                std::lock_guard publish(mutex);
                if(stopping || current!=generation || bytes>budget || size>budget-bytes) continue;
                if(!ready.emplace(std::move(key.value()),std::move(mesh)).second) continue;
                bytes+=size;
                if(!last) images=std::move(batch);
            } catch(const std::exception&) {
                // Report errors only if the player enters this cell and the
                // normal synchronous load also fails.
            }
        }
    }
public:
    // Keep the batch's byte charge until finish(), even when an upload
    // releases its CPU arrays. Never hold the decoder lock during GPU work.
    template<class Upload>
    void stage_one(Upload upload) {
        std::unique_lock lock(mutex,std::try_to_lock);
        if(!lock || ready.empty()) return;
        auto item=ready.extract(ready.begin());
        lock.unlock();
        if(!upload(item.key(),item.mapped())) deferred.insert(std::move(item));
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
    std::map<std::string,MeshData> finish(uint64_t& decoded_bytes) {
        std::unique_ptr<ImageBatch> retired;
        std::lock_guard lock(mutex);
        ++generation;
        pending.clear();
        retired=std::move(images);
        decoded_bytes=std::exchange(bytes,0);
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
