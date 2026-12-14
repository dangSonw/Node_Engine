#define SDL_MAIN_USE_CALLBACKS 1
#include "display.hpp"
#include "mesh_prefetch.hpp"
#include "channel.hpp"
#include "lan_game.hpp"
#include "graph_debugger.hpp"
#ifndef NODE_ENGINE_COMPILED
#include "preview_patch.hpp"
#endif
#include "input_devices.hpp"
#include <SDL3/SDL_main.h>
#include <algorithm>
#include <fstream>
#include <iostream>
#include <memory>
#include <optional>
#ifdef NODE_ENGINE_NODE_CODE
void RegisterEmbeddedNodeCode();
#endif
#ifdef NODE_ENGINE_COMPILED
void OnStart(rt::Ctx&);
void OnUpdate(rt::Ctx&);
void OnLateUpdate(rt::Ctx&);
void OnFixedUpdate(rt::Ctx&);
void OnQuit(rt::Ctx&);
void OnSceneLoaded(rt::Ctx&);
void BindEvents(rt::Ctx&);
rt::Json CompiledScene();
rt::Json CompiledProgram();
#endif
#ifdef NODE_ENGINE_GAME_CONFIG
rt::Json GameWindowSettings();
#endif
struct App {
    rt::Ctx ctx;
    rt::Json ir;
    std::unique_ptr<rt::Display> display;
    std::unique_ptr<rt::GamepadDevices> gamepads;
    std::unique_ptr<rt::Channel> channel;
    std::unique_ptr<rt::LanGame> lan;
    rt::GraphDebugger debugger;
    void configure_debugger(const rt::Json& options) {
        debugger.configure(options);
        if(!debugger.enabled()) { rt::graph_trace={}; return; }
        rt::graph_trace=[this](rt::Ctx& active,const char* kind) {
            if(!debugger.enabled() || !debugger.visit(active,kind)) return;
            release_cursor();
            rt::PauseAudioOutput(active,true);
            auto report=debugger.snapshot(active);
            report["event"]="debug_break";
            event(std::move(report));
            for(;;) {
                if(debugger.commands.empty()) debugger.receive(*channel);
                if(debugger.commands.empty()) {
                    SDL_PumpEvents();
                    if(SDL_HasEvent(SDL_EVENT_QUIT)) throw rt::DebugInterrupt{{{"command","quit"}}};
                    SDL_Delay(8);
                    continue;
                }
                const auto message=debugger.pop();
                const auto cmd=message.value("command",std::string{});
                if(cmd=="quit" || cmd=="stop") throw rt::DebugInterrupt{message};
                const bool resume=cmd=="debug_step" || cmd=="debug_continue";
                if(cmd=="debug_config") debugger.configure(message);
                else if(cmd=="debug_history") {
                    auto current=debugger.snapshot(active); current["event"]="debug_history"; event(std::move(current));
                } else if(!resume && cmd!="release_input") {
                    event({{"event","debug_notice"},{"message","Continue or stop the graph before "+cmd},{"id",message.value("id",0)}});
                    continue;
                }
                event({{"event","ack"},{"id",message.value("id",0)},{"command",cmd}});
                if(resume) {
                    debugger.resume(cmd=="debug_step");
                    previous=SDL_GetTicksNS();
                    rt::PauseAudioOutput(active,muted || !running);
                    event({{"event","debug_resumed"}});
                    return;
                }
            }
        };
    }
    std::filesystem::path root, save_root, capture_frames;
    bool running=false, started=false, quit=false;
    uint64_t previous=0, rendered=0, limit=0;
    bool redraw=true;
    unsigned edit_fps=30, play_fps=60, sample_frames=0;
    uint64_t last_render=0, last_sample=0, wake_lag=0;
    double render_ms=0;
    void report_metrics(uint64_t now) {
        if(!channel || now-last_sample<500000000) return;
        const double fps=sample_frames*1e9/double(now-last_sample);
        rt::Json metrics={{"event","metrics"},{"frame",ctx.frame},{"frame_ms",render_ms},{"render_fps",fps},
            {"entities",rt::EntityCount(ctx)},{"scene_draws",display->draws},{"scene_triangles",display->triangles},
            {"frustum_culled",display->culled},{"lod_swaps",display->lod_swaps},
            {"shadow_triangles",display->shadow_triangles},{"mirror_triangles",display->mirror_triangles},{"scene_width",display->scene_width},{"scene_height",display->scene_height}};
        if(display->gpu_timer) display->gpu_timer->collect();
        if(display->gpu_timer && display->gpu_timer->result) {
            metrics["gpu_pass_ms"]=*display->gpu_timer->result;
            metrics["gpu_animation_ms"]=display->gpu_timer->animation_ms;
        }
        event(std::move(metrics));
        sample_frames=0; last_sample=now;
    }
    size_t log_offset=0;
    std::string output, capture, audio_capture;
    std::vector<rt::InputEvent> pending_input;
    std::map<unsigned long long,std::vector<rt::InputEvent>> replay;
    std::map<unsigned long long,std::vector<rt::Json>> ui_replay;
    bool ui_replay_enabled=false;
    bool replay_enabled=false;
    bool trace_walk=false,trace_streaming=false;
    void walk_sample(const char* stage) {
        if(!trace_walk || !ctx.world) return;
        rt::Json sample={{"event","walk_input"},{"stage",stage},{"frame",ctx.frame},
            {"focused",input_focus()},{"sdl_focused",SDL_GetKeyboardFocus()==display->window},
            {"relative",SDL_GetWindowRelativeMouseMode(display->window)},{"settings",settings_open()},
            {"replay",replay_enabled},{"held",ctx.keys.contains("W")},
            {"pressed",ctx.input.pressed.contains("W")},{"released",ctx.input.released.contains("W")}};
        if(ctx.input.axes.contains("walk")) sample["walk"]=rt::InputAxis(ctx,"walk");
        const auto camera=rt::GetActiveCamera(ctx);
        if(!camera.id.empty()) sample["camera"]=rt::vec_json(rt::GetWorldPosition(ctx,camera));
        event(std::move(sample));
    }
    bool cursor_released=false;
    bool muted=false, editing=false, inspect_hud=false;
    int select_button=SDL_BUTTON_LEFT, orbit_button=SDL_BUTTON_RIGHT, pan_button=SDL_BUTTON_MIDDLE;
    bool invert_x=true, invert_y=true, cursor_zoom=true, reverse_wheel=false;
    SDL_Keymod zoom_modifier=SDL_KMOD_CTRL;
    bool dragging_zoom=false;
    glm::dvec2 zoom_pointer{};
    double pan_depth=5;
    std::optional<glm::dvec2> pan_pointer;
    bool game_menu=false, flat_preference=false;
    std::optional<glm::dvec2> pending_pick;
    bool supports_settings=false, preferred_vsync=true, current_vsync=true;
    bool settings_open() const { return display->play_settings && display->play_settings->open; }
    bool audio_muted() const { return display->play_settings ? display->play_settings->muted : muted; }
    void set_vsync(bool requested) {
        if(requested==current_vsync) return;
        auto mode=SDL_GPU_PRESENTMODE_VSYNC;
        if(!requested) {
            for(auto alternative:{SDL_GPU_PRESENTMODE_IMMEDIATE,SDL_GPU_PRESENTMODE_MAILBOX})
                if(SDL_WindowSupportsGPUPresentMode(display->gpu,display->window,alternative)) { mode=alternative; break; }
        }
        if(!SDL_SetGPUSwapchainParameters(display->gpu,display->window,SDL_GPU_SWAPCHAINCOMPOSITION_SDR_LINEAR,mode))
            throw std::runtime_error(SDL_GetError());
        current_vsync=mode==SDL_GPU_PRESENTMODE_VSYNC;
    }
    void reset_play_settings() {
        display->play_settings.reset();
        set_vsync(preferred_vsync);
        const auto& features=rt::FeatureMetadata(ctx);
        supports_settings=features.contains("3d") && features.at("3d").value("presentation",rt::Json::object()).value("play_settings",false);
    }
    void toggle_settings() {
        auto& panel=display->play_settings;
        if(!panel) {
            panel=std::make_unique<rt::PlaySettings>(display->gpu,display->window,rt::FeatureMetadata(ctx).at("3d"),
                                                     play_fps,current_vsync,display->render_scale,muted);
        } else {
            panel->open=!panel->open;
            panel->close_requested=false;
        }
        neutral_input();
        pending_input.clear();
        rt::ClearUiInput(ctx);
        sync_cursor();
        walk_sample("settings");
        redraw=true;
    }
    bool show_hud() const {
        // An unprojected overlay would intercept picks in the free inspection camera.
        return !inspect_hud || running || display->game_camera || rt::GetActiveCamera(ctx).id.empty();
    }
    void pick(double x,double y) {
        if(inspect_hud && show_hud()) {
            auto hit=rt::PickWidget(ctx,x,y);
            if(!hit.is_null()) { hit.update({{"event","widget_picked"},{"x",x},{"y",y}}); event(hit); return; }
        }
        if(!display->pick_camera_valid) return;
        const auto [origin,ray]=display->screen_ray(x,y);
        const auto hit=display->intersect(ctx,origin,ray);
        rt::Json picked={{"event","entity_picked"},{"entity",hit?hit->id:""},{"x",x},{"y",y}};
        if(hit) {picked["point"]=rt::vec_json(hit->point); picked["normal"]=rt::vec_json(hit->normal);}
        event(picked);
    }
    void configure_window(const rt::Json& options) {
        auto* window=display->window;
        const auto title=options.at("title").get<std::string>();
        if(!SDL_SetWindowTitle(window,title.c_str()) ||
           !SDL_SetWindowSize(window,options.at("width").get<int>(),options.at("height").get<int>()))
            throw std::runtime_error(SDL_GetError());
        const auto mode=options.at("mode").get<std::string>();
        if(mode=="Fullscreen" && !SDL_SetWindowFullscreen(window,true)) throw std::runtime_error(SDL_GetError());
        if(mode=="Maximized" && !SDL_MaximizeWindow(window)) throw std::runtime_error(SDL_GetError());
        game_menu=options.at("menu").get<bool>();
    }
    void show_game_menu() {
        auto* window=display->window;
        const bool full=(SDL_GetWindowFlags(window)&SDL_WINDOW_FULLSCREEN)!=0;
        const SDL_MessageBoxButtonData buttons[]={
            {SDL_MESSAGEBOX_BUTTON_RETURNKEY_DEFAULT|SDL_MESSAGEBOX_BUTTON_ESCAPEKEY_DEFAULT,0,"Resume"},
            {0,1,full?"Windowed":"Fullscreen"},{0,2,"Quit game"}};
        SDL_MessageBoxData menu{};
        menu.window=window; menu.title=SDL_GetWindowTitle(window); menu.message="Game paused";
        menu.numbuttons=3; menu.buttons=buttons;
        release_cursor();
        rt::PauseAudioOutput(ctx,true);
        int choice=-1;
        if(!SDL_ShowMessageBox(&menu,&choice)) throw std::runtime_error(SDL_GetError());
        if(choice==1 && !SDL_SetWindowFullscreen(window,!full)) throw std::runtime_error(SDL_GetError());
        quit=choice==2;
        rt::ClearInput(ctx); rt::ClearUiInput(ctx); pending_input.clear();
        previous=SDL_GetTicksNS();
        rt::PauseAudioOutput(ctx,audio_muted() || !running);
        sync_cursor();
    }
    ~App() { release_cursor(); ctx.ui.reset(); ctx.audio.reset(); }
    bool input_focus() const {
#ifdef _WIN32
        auto hwnd=static_cast<HWND>(SDL_GetPointerProperty(SDL_GetWindowProperties(display->window),SDL_PROP_WINDOW_WIN32_HWND_POINTER,nullptr));
        return GetFocus()==hwnd && GetForegroundWindow()==GetAncestor(hwnd,GA_ROOT);
#else
        return SDL_GetKeyboardFocus()==display->window;
#endif
    }
    bool mouse_inside() const {
#ifdef _WIN32
        POINT point{}; if(!GetCursorPos(&point)) return false;
        auto hwnd=static_cast<HWND>(SDL_GetPointerProperty(SDL_GetWindowProperties(display->window),SDL_PROP_WINDOW_WIN32_HWND_POINTER,nullptr));
        return WindowFromPoint(point)==hwnd;
#else
        return SDL_GetMouseFocus()==display->window;
#endif
    }
    void release_cursor() noexcept {
        if(display && display->window) { SDL_SetWindowRelativeMouseMode(display->window,false); SDL_ShowCursor(); }
    }
    void sync_cursor() {
        const bool active=running && !settings_open() && !replay_enabled && !ui_replay_enabled && !cursor_released && input_focus();
        const bool locked=active && ctx.input.cursor_locked;
        const bool visible=!locked && (!active || !mouse_inside() || ctx.input.cursor_visible);
        auto fail=[&](const char* operation) {
            const std::string error=SDL_GetError(); ctx.current_node=ctx.input.cursor_node;
            release_cursor(); throw std::runtime_error(std::string(operation)+": "+error);
        };
        if(SDL_GetWindowRelativeMouseMode(display->window)!=locked) {
            if(!SDL_SetWindowRelativeMouseMode(display->window,locked)) fail("Cannot change cursor lock");
            if(locked) rt::ClearUiInput(ctx);
        }
        if(SDL_CursorVisible()!=visible && !(visible ? SDL_ShowCursor() : SDL_HideCursor())) fail("Cannot change cursor visibility");
    }
    void event(rt::Json message) {
        if(message.value("event",std::string{})=="node_error") message["scene"]=ctx.scene_name;
        if(channel) channel->send(message);
        else std::cout<<message.dump()<<"\n"<<std::flush;
    }
    void state() { event({{"event","state"},{"state",running?"running":started?"paused":"stopped"}}); }
    void neutral_input() {
        rt::ClearInput(ctx);
        if(gamepads) gamepads->reset(ctx,input_focus());
        if(!replay_enabled) {
            float x=0,y=0; SDL_GetMouseState(&x,&y);
            ctx.input.mouse_position={x,y,0};
        }
    }
    std::map<std::string,rt::MeshData> scene_meshes(const rt::Ctx& target) {
        std::map<std::string,rt::MeshData> data;
        {
            rt::ModelImages shared;
            for(const auto& key:rt::ResidentMeshes(target)) {
                if(key.starts_with("@tilemap:")) continue;
                const auto path=std::filesystem::weakly_canonical(root/std::filesystem::u8path(key));
                data.emplace(key,rt::LoadGltf(path,display->image_decoders.get(),&shared));
            }
        }
        // Reuse decoded pixels only within this load. A later reload must
        // see edits even when the path and dimensions are unchanged.
        rt::SceneImages images;
        size_t sprite_bytes=0;
        const auto sprite_assets=rt::SpriteAssets(target);
        std::map<std::string,rt::Json> sprite_by_id;
        for(const auto& asset:sprite_assets) {
            sprite_by_id.emplace(asset.at("id").get<std::string>(),asset);
            const auto previous_count=images.size();
            auto mesh=rt::LoadSprite(root,asset,images);
            if(images.size()!=previous_count) sprite_bytes+=mesh.images[0].bytes();
            if(sprite_bytes>256*1024*1024) throw std::runtime_error("Scene sprite texture budget exceeds 256 MiB");
            data.emplace("@sprite:"+asset.at("id").get<std::string>(),std::move(mesh));
        }
        for(const auto& tilemap:rt::TilemapAssets(target)) {
            const auto id=tilemap.at("id").get<std::string>();
            const auto sprite=sprite_by_id.find(tilemap.at("sprite").get<std::string>());
            if(sprite==sprite_by_id.end()) throw std::runtime_error("Tilemap references an unknown sprite asset");
            const auto& atlas=data.at("@sprite:"+sprite->first);
            data.emplace("@tilemap:"+id,rt::LoadTilemap(atlas,tilemap,sprite->second));
        }
        const auto features=rt::FeatureMetadata(target);
        std::vector<std::string> runtime_textures;
        if(features.contains("2d") && features.at("2d").is_object()) {
            const auto& two_d=features.at("2d");
            if(two_d.contains("runtime_textures") && two_d.at("runtime_textures").is_array())
                for(const auto& path:two_d.at("runtime_textures")) runtime_textures.push_back(path.get<std::string>());
            if(two_d.contains("tilemap") && two_d.at("tilemap").is_object() &&
               two_d.at("tilemap").contains("runtime_textures") && two_d.at("tilemap").at("runtime_textures").is_array())
                for(const auto& path:two_d.at("tilemap").at("runtime_textures")) runtime_textures.push_back(path.get<std::string>());
        }
        std::string feature_normal_map;
        if(features.contains("3d") && features.at("3d").is_object()) {
            const auto& three_d=features.at("3d");
            if(three_d.contains("environment")) {
                const auto atlas=three_d.at("environment").at("atlas").get<std::string>();
                data.emplace("@environment:"+atlas,rt::LoadRuntimeTexture(root,atlas,images));
            }
            if(three_d.contains("pbr") && three_d.at("pbr").is_object() && three_d.at("pbr").contains("normal_map") && three_d.at("pbr").at("normal_map").is_string()) {
                feature_normal_map=three_d.at("pbr").at("normal_map").get<std::string>();
                runtime_textures.push_back(feature_normal_map);
            }
        }
        std::sort(runtime_textures.begin(),runtime_textures.end()); runtime_textures.erase(std::unique(runtime_textures.begin(),runtime_textures.end()),runtime_textures.end());
        for(const auto& path:runtime_textures)
            data.emplace("@runtime_texture:"+path,rt::LoadRuntimeTexture(root,path,images));
        if(!feature_normal_map.empty())
            data.emplace("@pbr_normal:"+feature_normal_map,rt::LoadRuntimeTexture(root,feature_normal_map,images));
        return data;
    }
    rt::Array<rt::Vec2> resident_cells;
    rt::MeshPrefetch prefetch;
    uint64_t prefetch_budget=0,cache_budget=0,upload_budget=0;
    void update_residency(bool initial=false) {
        uint64_t decoded_bytes=0,worker_ns=0;
        if(initial) {
            prefetch.finish(decoded_bytes);
            decoded_bytes=0;
            prefetch_budget=cache_budget=upload_budget=0;
            if(rt::StreamsMeshes(ctx)) {
                const auto& config=rt::FeatureMetadata(ctx).at("gameplay").at("world_streaming");
                prefetch_budget=config.value("prefetch_mib",0u)*1024ull*1024ull;
                cache_budget=config.value("cache_mib",0u)*1024ull*1024ull;
                if(prefetch_budget && cache_budget)
                    upload_budget=config.value("upload_mib_per_frame",0u)*1024ull*1024ull;
            }
        }
        if(!rt::StreamsMeshes(ctx)) return;
        const auto begin=SDL_GetTicksNS();
        const bool moved=resident_cells!=ctx.streamed_chunks;
        std::set<std::string> adjacent;
        if(prefetch_budget && (initial || moved)) adjacent=rt::AdjacentMeshes(ctx);
        size_t hits=0;
        if(!initial) {
            try {
                if(prefetch_budget && moved) {
                    auto ready=prefetch.finish(decoded_bytes,&worker_ns);
                    const auto count=ready.size();
                    display->stream_meshes(ctx,root,&ready,&adjacent);
                    hits=count-ready.size();
                } else if(!display->stream_meshes(ctx,root) && !moved) return;
                hits+=display->staged_hits;
            } catch(...) {
                // The renderer still owns the previous set. Keep the paused
                // preview drawable if a newly entered cell has a broken asset.
                ctx.streamed_chunks=resident_cells;
                throw;
            }
        }
        resident_cells=ctx.streamed_chunks;
        std::erase_if(adjacent,[&](const auto& path){ return display->meshes.contains(path); });
        const auto requests=prefetch.schedule(root,std::move(adjacent),prefetch_budget,display->image_decoders);
        uint64_t bytes=0, textures=0;
        std::set<SDL_GPUTexture*> unique_textures;
        rt::Json paths=rt::Json::array();
        for(const auto& [path,mesh]:display->meshes) {
            if(path.starts_with("@")) continue;
            paths.push_back(path);
            bytes+=mesh->resource_bytes;
            textures+=mesh->textures.size();
            if(trace_streaming)
                for(const auto& texture:mesh->textures) unique_textures.insert(texture.get());
        }
        rt::Json change={{"event","streaming"},{"frame",ctx.frame},{"chunks",rt::ToJson(resident_cells)},
               {"meshes",paths},{"textures",textures},{"resource_bytes",bytes},
               {"cached_mesh_bytes",display->cached_mesh_bytes},{"reused_meshes",display->stream_reuses},
               {"prefetch_requests",requests},{"prefetch_bytes",decoded_bytes},{"prefetch_hits",hits},
               {"staged_hits",display->staged_hits},
               {"sync_loads",display->stream_loads},{"sync_load_ms",display->stream_load_ns/1e6},
               {"sync_upload_ms",display->stream_upload_ns/1e6},
               {"sync_ms",initial ? 0. : double(SDL_GetTicksNS()-begin)/1e6}};
        if(trace_streaming) {
            change["unique_textures"]=unique_textures.size();
            change["decode_ms"]=worker_ns/1e6;
            change["gpu_mesh_bytes"]=bytes+display->cached_mesh_bytes+display->staged_bytes;
        }
        event(std::move(change));
    }
    void reset(const rt::Json* replacement=nullptr) {
        pending_pick.reset();
        if(display->gizmo) display->gizmo->cancel(ctx);
#ifdef NODE_ENGINE_COMPILED
        const auto program=CompiledProgram();
#else
        const auto& program=replacement ? *replacement : ir;
#endif
        rt::Ctx next;
        next.saves.base=save_root;
#ifdef NODE_ENGINE_COMPILED
        rt::ConfigureSceneProject(next,program,root,limit==0,BindEvents,OnFixedUpdate);
#else
        rt::ConfigureSceneProject(next,program,root,limit==0);
#endif
        auto uses_ui=[](const rt::Json& p) {return !p.at("scene").value("ui_assets",rt::Json::array()).empty();};
        if(program.contains("scenes")) {for(const auto& p:program.at("scenes")) if(uses_ui(p)) display->ensure_ui_renderer();}
        else if(uses_ui(program)) display->ensure_ui_renderer();
        rt::PrepareAudio(next,root,limit==0);
        rt::PrepareAnimations(next,root);
        rt::PrepareUi(next,root,display->ui_renderer.get(),display->window,false); display->update_ui(next);
        const auto next_meshes=scene_meshes(next);
        rt::VerifyGameResources(next);
        auto prepared=display->prepare_upload(next_meshes);
        rt::SuspendUiPlatform(ctx); display->commit_upload(std::move(prepared));
        ctx=std::move(next); log_offset=0; running=false; started=false;
        update_residency(true);
        reset_play_settings();
        rt::ActivateUiPlatform(ctx);
        cursor_released=false; release_cursor();
        pending_input.clear();
        if(replacement) ir=*replacement;
        std::set<SDL_GPUTexture*> unique_textures;
        uint64_t texture_bytes=0,texture_bindings=0;
        for(const auto& [path,mesh]:next_meshes) {
            const auto& textures=display->meshes.at(path)->textures;
            texture_bindings+=textures.size();
            for(size_t i=0;i<textures.size();++i)
                if(unique_textures.insert(textures[i].get()).second) texture_bytes+=mesh.images[i].bytes();
            event({{"event","asset_loaded"},{"path",path},{"vertices",mesh.vertices.size()},{"triangles",mesh.indices.size()/3}});
        }
        event({{"event","scene_loaded"},{"scene",ctx.scene_name},{"mesh_instances",rt::RenderEntities(ctx).size()},
               {"unique_meshes",next_meshes.size()},{"texture_bindings",texture_bindings},
               {"unique_textures",unique_textures.size()},{"texture_upload_bytes",texture_bytes}});
    }
    void loaded() {
        if(lan) lan->reset(ctx.replication_authority,ctx.replicated_values);
        rt::StartEntityLifecycle(ctx); rt::DrainEvents(ctx);
#ifdef NODE_ENGINE_COMPILED
        OnSceneLoaded(ctx);
#else
        const auto& events=rt::CurrentSceneProgram(ctx).at("events");
        if(events.contains("scene_loaded")) rt::Execute(ctx,events.at("scene_loaded"));
#endif
        rt::DrainEvents(ctx);
    }
    void process_scene_change() {
        if(ctx.quit_requested) {rt::CancelSceneChange(ctx); return;}
        if(!rt::SceneChangePending(ctx)) return;
        std::optional<std::map<std::string,std::shared_ptr<rt::GpuMesh>>> prepared;
        if(rt::ProcessSceneChange(ctx,[&](const rt::Ctx& next) {prepared=display->prepare_upload(scene_meshes(next));},
            [&] {display->commit_upload(std::move(*prepared));},display->ui_renderer.get(),display->window)) {
            update_residency(true);
            reset_play_settings();
            pending_input.clear(); if(!replay_enabled) neutral_input();
            rt::PauseAudioOutput(ctx,audio_muted() || !running);
            event({{"event","scene_changed"},{"scene",ctx.scene_name}});
            loaded(); display->update_ui(ctx); rt::DrainUiEvents(ctx);
        }
        rt::DrainEvents(ctx);
    }
    void process_game_persistence() {
        if(!rt::GameSavePending(ctx)) return;
        std::optional<std::map<std::string,std::shared_ptr<rt::GpuMesh>>> prepared;
        if(rt::ProcessGamePersistence(ctx,[&](const rt::Ctx& next) {
            if(next.scene_name!=ctx.scene_name || rt::StreamsMeshes(next)) prepared=display->prepare_upload(scene_meshes(next));
            else display->validate_checkpoint_resources(next);
        },display->ui_renderer.get(),display->window,[&] {if(prepared) display->commit_upload(std::move(*prepared));})) {
            if(lan) lan->reset(ctx.replication_authority,ctx.replicated_values);
            update_residency(true);
            pending_input.clear();
            reset_play_settings();
            // Physical buttons belong to this session, not the saved keyboard state.
            // Replay keeps the checkpoint state for exact deterministic continuation.
            if(!replay_enabled) neutral_input();
            rt::PauseAudioOutput(ctx,audio_muted() || !running);
            event({{"event","scene_restored"},{"scene",ctx.scene_name}});
        }
        rt::DrainEvents(ctx);
    }
    void start() {
        cursor_released=false;
        if(!running) { neutral_input(); rt::ClearUiInput(ctx); pending_input.clear(); }
        if(!started) {
            ctx.remaining=ctx.budget;
            loaded();
#ifdef NODE_ENGINE_COMPILED
            OnStart(ctx);
#else
            rt::Execute(ctx,rt::CurrentSceneProgram(ctx).at("events").at("start"));
#endif
            rt::DrainEvents(ctx);
            display->update_ui(ctx);
            rt::DrainUiEvents(ctx);
            started=true;
            process_scene_change();
            process_game_persistence();
        }
        rt::PauseAudioOutput(ctx,audio_muted());
        update_residency();
        running=true; previous=SDL_GetTicksNS(); state();
        sync_cursor();
        walk_sample("start");
    }
    void update(double elapsed) {
        rt::BeginGameFrame(ctx,elapsed,std::min(.1,elapsed));
        if(lan) lan->update(SDL_GetTicks(),ctx.replicated_values,ctx.replication_revision);
        if(replay_enabled) {
            auto input=replay.find(ctx.frame);
            rt::AdvanceInput(ctx,input==replay.end() ? std::vector<rt::InputEvent>{} : input->second);
        } else rt::AdvanceInput(ctx,pending_input);
        pending_input.clear();
        ctx.remaining=ctx.budget;
        rt::AdvanceContinuations(ctx); rt::DrainEvents(ctx);
        if(auto input=ui_replay.find(ctx.frame); input!=ui_replay.end()) rt::AdvanceUiInput(ctx,input->second);
        rt::DrainUiEvents(ctx);
#ifdef NODE_ENGINE_COMPILED
        OnUpdate(ctx);
#else
        rt::Execute(ctx,rt::CurrentSceneProgram(ctx).at("events").at("update"));
#endif
        rt::DrainEvents(ctx);
        rt::AdvanceTimers(ctx);
        rt::DrainEvents(ctx);
        if(!ctx.time_frozen) rt::AdvancePhysics(ctx);
        rt::AdvanceAudio(ctx,ctx.unscaled_dt);
        rt::AdvanceAnimations(ctx);
        rt::AdvanceSpriteStates(ctx);
        rt::DrainEvents(ctx);
#ifdef NODE_ENGINE_COMPILED
        OnLateUpdate(ctx);
#else
        if(rt::CurrentSceneProgram(ctx).at("events").contains("late_update")) rt::Execute(ctx,rt::CurrentSceneProgram(ctx).at("events").at("late_update"));
#endif
        rt::DrainEvents(ctx);
        rt::EndGameFrame(ctx);
        display->update_ui(ctx);
        rt::DrainUiEvents(ctx);
        process_scene_change();
        process_game_persistence();
        update_residency();
        sync_cursor();
        if(trace_walk && (ctx.keys.contains("W") || ctx.input.released.contains("W"))) walk_sample("update");
    }
    SDL_AppResult finish() {
        rt::graph_trace={};
        quit=true; running=false; release_cursor();
        bool okay=true;
        try {
            if(started) rt::FinishApplication(ctx,[&]() {
#ifdef NODE_ENGINE_COMPILED
                OnQuit(ctx);
#else
                if(rt::CurrentSceneProgram(ctx).at("events").contains("quit")) rt::Execute(ctx,rt::CurrentSceneProgram(ctx).at("events").at("quit"));
#endif
            },[&]() { display->update_ui(ctx); },[&]() { process_game_persistence(); });
        } catch(const std::exception& e) {
            okay=false; rt::CancelGamePersistence(ctx); rt::CancelSceneChange(ctx);
            event({{"event","node_error"},{"node",ctx.current_node},{"message",e.what()}});
        }
        while(log_offset<ctx.logs.size()) event({{"event","log"},{"message",ctx.logs[log_offset++]}});
        rt::FinishAudioCapture(ctx);
        if(!capture.empty()) {
            update_residency();
            display->screenshot(std::filesystem::u8path(capture));
            display->render(ctx);
            if(display->completed_capture.empty()) throw std::runtime_error("Cannot capture the closing game window");
            event({{"event","capture_done"},{"path",capture},{"width",display->width},{"height",display->height}});
        }
        if(!output.empty()) {
            std::ofstream out(std::filesystem::u8path(output));
            if(!out || !(out<<rt::Snapshot(ctx).dump(2))) throw std::runtime_error("Cannot write final game state");
        }
        event({{"event","application_quit"},{"started",started},{"success",okay},{"frame",ctx.frame}});
        return okay ? SDL_APP_SUCCESS : SDL_APP_FAILURE;
    }
#ifndef NODE_ENGINE_COMPILED
    // Render a bounded set of inspection views without advancing game time or
    // changing the authored camera, orbit navigation, or the selected entity.
    void capture_views(const rt::Json& message) {
        auto& d=*display;
        auto response=rt::Json{{"event","views_done"},{"id",message.at("id")},{"frame",ctx.frame}};
        auto saved=std::make_tuple(d.game_camera,d.flat_view,d.auto_frame,d.needs_initial_frame,
                                   d.yaw,d.pitch,d.distance,d.target);
        try {
            const auto& views=message.at("views");
            if(running || !views.is_array() || views.empty() || views.size()>6)
                throw std::runtime_error("Pause preview before capturing 1-6 views");
            auto frames=rt::Json::array();
            for(const auto& view:views) {
                d.game_camera=view.value("game",false);
                d.flat_view=false;
                if(!d.game_camera) {
                    auto focus=view.value("focus",std::string{});
                    if(!focus.empty() && !rt::EntityExists(ctx,{focus}))
                        throw std::runtime_error("Unknown focus entity: "+focus);
                    d.frame_scene(ctx,focus);
                    d.auto_frame=false;
                    d.yaw=view.at("yaw").get<double>();
                    d.pitch=view.at("pitch").get<double>();
                    d.distance=view.value("distance",d.distance);
                }
                const auto path=view.at("path").get<std::string>();
                d.screenshot(std::filesystem::u8path(path));
                d.render(ctx,{},{},d.game_camera);
                if(d.completed_capture.empty()) throw std::runtime_error("Could not capture frame");
                d.completed_capture.clear();
                frames.push_back({{"path",path},{"width",d.width},{"height",d.height}});
            }
            response["views"]=std::move(frames);
            response["widgets"]=rt::InspectUiLayout(ctx);
        } catch(const std::exception& error) {
            d.screenshot({});
            d.completed_capture.clear();
            response["error"]=error.what();
        }
        std::tie(d.game_camera,d.flat_view,d.auto_frame,d.needs_initial_frame,
                 d.yaw,d.pitch,d.distance,d.target)=saved;
        event(std::move(response));
    }
#endif
    void command(const rt::Json& m) {
        ctx.current_node.clear();
        auto cmd=m.at("command").get<std::string>();
        redraw=true;
        if(cmd=="render_preferences") {
            edit_fps=std::clamp(m.value("editor_fps",30),1,240);
            play_fps=std::clamp(m.value("play_fps",60),1,240);
            preferred_vsync=m.value("vsync",true);
            set_vsync(preferred_vsync);
            if(display->play_settings) {
                display->play_settings->fps=play_fps;
                display->play_settings->vsync=current_vsync;
            }
        }
        else if(cmd=="debug_config") configure_debugger(m);
        else if(cmd=="debug_history") {
            auto report=debugger.snapshot(ctx); report["event"]="debug_history"; event(std::move(report));
        }
        else if(cmd=="play") start();
        else if(cmd=="step") {
            if(!started || running) throw std::runtime_error("Pause playback before stepping");
            update(1.0/60.0);
            event({{"event","frame_stepped"},{"frame",ctx.frame}});
        }
        else if(cmd=="mute") {
            muted=m.at("enabled").get<bool>();
            if(display->play_settings) display->play_settings->muted=muted;
            rt::PauseAudioOutput(ctx,audio_muted() || !running);
        }
        else if(cmd=="edit_view") {
            editing=m.at("enabled").get<bool>();
            display->flat_view=editing && flat_preference;
            if(editing && settings_open()) toggle_settings();
            inspect_hud=editing && m.value("hud",false);
            if(!editing) display->isolated.clear();
            if(!editing && display->gizmo) {
                display->gizmo->cancel(ctx);
                display->gizmo.reset();
                pending_pick.reset();
            }
        }
        else if(cmd=="inspect_point") {
            const auto x=m.at("x").get<double>(),y=m.at("y").get<double>();
            if(!inspect_hud || running || !(x>=0 && x<=1 && y>=0 && y<=1))
                throw std::runtime_error("Point inspection requires a paused inspector and normalized coordinates");
            pick(x,y);
        }
        else if(cmd=="scene_gizmo") {
            if(editing && !running) {
                if(!display->gizmo)
                    display->gizmo=std::make_unique<rt::SceneGizmo>(display->gpu,display->window);
                if(display->gizmo) display->gizmo->configure(ctx,m);
            }
        }
        else if(cmd=="trace_surface_ray") {
            if(!editing) throw std::runtime_error("Surface ray queries require Scene view");
            auto vector=[&](const char* key){
                const auto& v=m.at(key);
                if(!v.is_array() || v.size()!=3) throw std::runtime_error("Expected three ray coordinates");
                return rt::finite(rt::Vec3(v[0].get<double>(),v[1].get<double>(),v[2].get<double>()));
            };
            auto origin=vector("origin"), dir=vector("direction");
            if(glm::length(dir)<1e-10) throw std::runtime_error("Ray direction must be nonzero");
            auto hit=display->intersect(ctx,origin,glm::normalize(dir),m.value("exclude",std::string{}));
            const auto& q=*display->ray_query;
            rt::Json answer={{"event","surface_ray"},{"request",m.at("id")},{"backend",q.backend},{"detail",q.detail},
                {"blas_builds",q.blas_builds},{"tlas_builds",q.tlas_builds},{"tlas_updates",q.tlas_updates},{"entity",hit?hit->id:""}};
            if(hit){answer["point"]=rt::vec_json(hit->point);answer["normal"]=rt::vec_json(hit->normal);}
            event(answer);
        }
        else if(cmd=="place_entity") {
            if(!editing || started) throw std::runtime_error("Surface placement requires Scene view");
            std::optional<glm::dvec2> screen;
            if(m.contains("x")) screen.emplace(m.at("x").get<double>(),m.at("y").get<double>());
            auto result=display->placement(ctx,{m.at("entity").get<std::string>()},m.value("align",false),screen);
            result["request"]=m.at("id");
            event(result);
        }
        else if(cmd=="render_scale") {
            display->render_scale=std::clamp(m.at("scale").get<double>(),.25,1.);
            if(display->play_settings) display->play_settings->scale=float(display->render_scale);
        }
        else if(cmd=="profile_gpu") {
            if(m.at("enabled").get<bool>()) {
                if(!display->gpu_timer) display->gpu_timer=std::make_unique<rt::GpuTimer>(display->gpu);
            } else display->gpu_timer.reset();
        }
        else if(cmd=="camera_thumbnail" && editing) {
            rt::EntityRef id{m.at("entity").get<std::string>()};
            if(!rt::HasCamera(ctx,id)) throw std::runtime_error("Select a camera to preview");
            const auto path=m.at("path").get<std::string>();
            display->thumbnail_aspect=std::clamp(m.value("aspect",16./9),.1,10.);
            display->render(ctx,id,std::filesystem::u8path(path));
            event({{"event","camera_thumbnail"},{"entity",id.id},{"path",path}});
        }
        else if(cmd=="editor_camera_pose" && editing) {
            event({{"event","editor_camera_pose"},{"target",rt::vec_json(display->target)},{"distance",display->distance},
                   {"yaw",display->yaw},{"pitch",display->pitch},{"flat",display->flat_view},{"pan_depth",pan_depth}});
        }
        else if(cmd=="align_camera" && editing) {
            rt::EntityRef id{m.at("entity").get<std::string>()};
            if(!rt::HasCamera(ctx,id)) throw std::runtime_error("Select a camera to align");
            const auto parent=rt::GetParent(ctx,id);
            auto eye=display->target+display->orbit_back()*display->distance;
            const auto previous=rt::GetPosition(ctx,id),angles=rt::GetRotation(ctx,id);
            if(!parent.id.empty()) eye=rt::Vec3(glm::inverse(rt::GetWorldMatrix(ctx,parent))*glm::dvec4(eye,1));
            rt::SetPosition(ctx,id,rt::finite(eye));
            try {rt::CameraLookAt(ctx,id,display->target,{0,1,0});}
            catch(...) {rt::SetPosition(ctx,id,previous); throw;}
            event({{"event","camera_aligned"},{"entity",id.id},{"position",rt::vec_json(eye)},
                   {"rotation",rt::vec_json(rt::GetRotation(ctx,id))}});
            rt::SetPosition(ctx,id,previous); rt::SetRotation(ctx,id,angles);
        }
        else if(cmd=="isolate_selection" && editing) {
            display->isolated=m.at("entities").get<std::set<std::string>>();
        }
        else if(cmd=="viewport_navigation") {
            const int s=m.value("select",1),o=m.value("orbit",3),p=m.value("pan",2);
            if(std::min({s,o,p})<1 || std::max({s,o,p})>5 || s==o || o==p || s==p)
                throw std::runtime_error("Viewport mouse bindings must be distinct buttons");
            select_button=s; orbit_button=o; pan_button=p;
            int modifier=m.value("zoom_modifier",2);
            zoom_modifier=modifier==2?SDL_KMOD_CTRL:modifier==3?SDL_KMOD_SHIFT:modifier==4?SDL_KMOD_ALT:SDL_KMOD_NONE;
            pan_pointer.reset();
            invert_x=m.value("invert_x",true); invert_y=m.value("invert_y",true);
            cursor_zoom=m.value("cursor_zoom",true); reverse_wheel=m.value("reverse_wheel",false);
            flat_preference=m.value("flat",false);
            display->flat_view=editing && flat_preference;
        }
        else if(cmd=="focus_entity") {
            display->game_camera=false;
            display->frame_scene(ctx,m.at("entity").get<std::string>());
        }
        else if(cmd=="pause") { if(settings_open()) toggle_settings(); rt::PauseAudioOutput(ctx,true); running=false; release_cursor(); rt::ClearInput(ctx); rt::ClearUiInput(ctx); pending_input.clear(); state(); }
        else if(cmd=="release_input") {
            cursor_released=true; release_cursor();
            // Foreign-window focus changes do not always reach SDL as focus events.
            if(running && !replay_enabled) {
                if(pending_input.empty() || !pending_input.back().releases_all()) pending_input.push_back({});
                if(pending_input.size()>100000) throw std::runtime_error("Input event queue exceeded 100000 events");
                rt::ClearUiInput(ctx);
            }
        }
        else if(cmd=="stop") { debugger.clear(); reset(); state(); }
        else if(cmd=="quit") { quit=true; release_cursor(); }
#ifndef NODE_ENGINE_COMPILED
        else if(cmd=="patch_ir") {
            auto next=m.at("ir");
            const auto scenes=next.find("scenes");
            const auto* active=scenes==next.end()?&next:(scenes->contains(ctx.scene_name)?&scenes->at(ctx.scene_name):nullptr);
            if(active && !active->at("scene").value("ui_assets",rt::Json::array()).empty()) display->ensure_ui_renderer();
            const bool applied=rt::PatchPreviewProgram(ctx,next,display->ui_renderer.get(),display->window);
            if(applied) ir.swap(next);
            event({{"event","preview_patched"},{"applied",applied},{"id",m.value("id",0)},{"frame",ctx.frame}});
        }
#endif
        else if(cmd=="load_ir") {
#ifdef NODE_ENGINE_COMPILED
            throw std::runtime_error("Compiled game cannot replace its graph at runtime");
#else
            if(m.at("ir").at("version")!=1) throw std::runtime_error("Unsupported IR");
            const auto& replacement=m.at("ir");
            const bool keep_view=editing && !display->needs_initial_frame;
            const auto pivot=display->target;
            const auto distance=display->distance;
            reset(&replacement);
            if(keep_view) {
                display->target=pivot; display->distance=distance;
                display->auto_frame=false; display->needs_initial_frame=false;
            }
            state();
#endif
        } else if(cmd=="set_property") {
            rt::EntityRef entity{m.at("entity").get<std::string>()};
            auto value=rt::vec_from_json(m.at("value"));
            const auto prop=m.at("property").get<std::string>();
            if(prop=="position") rt::SetPosition(ctx,entity,value);
            else if(prop=="rotation") rt::SetRotation(ctx,entity,value);
            else if(prop=="scale") rt::SetScale(ctx,entity,value);
            else throw std::runtime_error("Unknown entity property");
            event({{"event","property_changed"},{"entity",m.at("entity")},{"property",prop},{"value",m.at("value")}});
        } else if(cmd=="snapshot") event({{"event","snapshot"},{"state",rt::Snapshot(ctx)}});
        else if(cmd=="cursor_status") {
            sync_cursor();
            event({{"event","cursor_status"},{"requested_visible",ctx.input.cursor_visible},{"requested_locked",ctx.input.cursor_locked},
                {"relative",SDL_GetWindowRelativeMouseMode(display->window)},{"visible",SDL_CursorVisible()},
                {"focused",input_focus()},{"sdl_focused",SDL_GetKeyboardFocus()==display->window},
                {"window_focus_flag",bool(SDL_GetWindowFlags(display->window)&SDL_WINDOW_INPUT_FOCUS)},{"released",cursor_released}});
        }
        else if(cmd=="begin_audio_capture") rt::BeginAudioCapture(ctx,std::filesystem::u8path(m.at("path").get<std::string>()));
        else if(cmd=="end_audio_capture") rt::FinishAudioCapture(ctx);
        else if(cmd=="audio_output_status") event({{"event","audio_output_status"},{"status",rt::AudioOutputStatus(ctx)}});
        else if(cmd=="frame_scene") display->frame_scene(ctx);
        else if(cmd=="view_camera") display->game_camera=m.at("game").get<bool>();
        else if(cmd=="camera") {
            display->yaw=m.value("yaw",display->yaw);
            display->pitch=std::clamp(m.value("pitch",display->pitch),-85.0,85.0);
            display->distance=std::max(.1,m.value("distance",display->distance));
            if(m.contains("distance")) display->auto_frame=false;
        } else if(cmd=="capture") display->screenshot(std::filesystem::u8path(m.at("path").get<std::string>()));
#ifndef NODE_ENGINE_COMPILED
        else if(cmd=="capture_views") capture_views(m);
#endif
        else if(cmd=="capture_passes") {
            auto directory=std::filesystem::u8path(m.at("directory").get<std::string>());
            if(!std::filesystem::is_directory(directory)) throw std::runtime_error("Frame capture directory is missing");
            display->pass_capture_directory=directory;
        }
        else throw std::runtime_error("Unknown runtime command: "+cmd);
        event({{"event","ack"},{"id",m.value("id",0)},{"command",cmd}});
    }
};
static SDL_AppResult report_app_failure(const std::exception& error) {
#ifdef __ANDROID__
    SDL_LogError(SDL_LOG_CATEGORY_APPLICATION,"%s",error.what());
#else
    std::cerr<<error.what()<<"\n";
#endif
    return SDL_APP_FAILURE;
}

SDL_AppResult SDL_AppInit(void** state,int argc,char** argv) {
    auto* app=new App; *state=app;
    try {
#ifdef NODE_ENGINE_NODE_CODE
        RegisterEmbeddedNodeCode();
#endif
        std::string socket,ir_path;
        int preview_width=0,preview_height=0;
        app->root=std::filesystem::current_path();
        for(int i=1;i<argc;++i) {
            std::string a=argv[i];
            auto next=[&]() { if(++i>=argc) throw std::runtime_error("Missing argument: "+a); return std::string(argv[i]); };
            if(a=="--socket") socket=next();
            else if(a=="--host-game" || a=="--join-game") {
                if(app->lan) throw std::runtime_error("Specify one LAN game endpoint");
                app->lan=std::make_unique<rt::LanGame>(a=="--host-game",next());
            }
            else if(a=="--ir") ir_path=next();
            else if(a=="--viewport-size") {
                auto dimension=[&]() {
                    const auto value=next();
                    const bool digits=!value.empty() && value.size()<=4 && value.find_first_not_of("0123456789")==std::string::npos;
                    const int pixels=digits ? std::stoi(value) : 0;
                    if(pixels<1 || pixels>8192)
                        throw std::runtime_error("--viewport-size requires width and height between 1 and 8192");
                    return pixels;
                };
                preview_width=dimension();
                preview_height=dimension();
            }
            else if(a=="--project-root") app->root=std::filesystem::u8path(next());
            else if(a=="--frames") app->limit=std::stoull(next());
            else if(a=="--save-root") app->save_root=std::filesystem::u8path(next());
            else if(a=="--capture") app->capture=next();
            else if(a=="--capture-frames") app->capture_frames=std::filesystem::u8path(next());
            else if(a=="--audio-output") app->audio_capture=next();
            else if(a=="--output") app->output=next();
            else if(a=="--trace-walk") app->trace_walk=true;
            else if(a=="--trace-streaming") app->trace_streaming=true;
            else if(a=="--ui-replay") {
                std::ifstream file(std::filesystem::u8path(next()));
                if(!file) throw std::runtime_error("Cannot open UI replay");
                rt::Json data; file>>data; app->ui_replay=rt::LoadUiReplay(data); app->ui_replay_enabled=true;
            }
            else if(a=="--input-replay") {
                auto path=std::filesystem::u8path(next());
                std::ifstream file(path);
                if(!file) throw std::runtime_error("Cannot open input replay");
                rt::Json data; file>>data;
                app->replay=rt::LoadInputReplay(data); app->replay_enabled=true;
            }
            else throw std::runtime_error("Unknown argument: "+a);
        }
        if(!app->capture_frames.empty()) {
            if(!app->limit || !socket.empty() || !std::filesystem::is_directory(app->capture_frames))
                throw std::runtime_error("--capture-frames requires a directory and standalone --frames playback");
            // Ignore physical input even when recording a game with no replay file.
            app->replay_enabled=true;
            app->ui_replay_enabled=true;
        }
#ifndef NODE_ENGINE_COMPILED
        std::ifstream file(std::filesystem::u8path(ir_path));
        if(!file) throw std::runtime_error("Cannot open IR: "+ir_path);
        file>>app->ir;
        if(app->ir.at("version")!=1) throw std::runtime_error("Unsupported IR");
#endif
        if(!socket.empty()) { app->channel=std::make_unique<rt::Channel>(); app->channel->connect(socket); }
#if defined(_WIN32) && defined(NODE_ENGINE_COMPILED)
        SDL_SetHint(SDL_HINT_WINDOWS_INTRESOURCE_ICON,"1");
        SDL_SetHint(SDL_HINT_WINDOWS_INTRESOURCE_ICON_SMALL,"1");
#endif
        app->display=std::make_unique<rt::Display>();
        app->display->editor_geometry=bool(app->channel);
#ifdef NODE_ENGINE_GAME_CONFIG
        if(!app->channel) app->configure_window(GameWindowSettings());
#endif
        if(preview_width && !SDL_SetWindowSize(app->display->window,preview_width,preview_height))
            throw std::runtime_error(SDL_GetError());
        if(!app->replay_enabled && !app->ui_replay_enabled) app->gamepads=std::make_unique<rt::GamepadDevices>();
        app->event({{"event","hello"},{"protocol_version",1},{"renderer",SDL_GetGPUDeviceDriver(app->display->gpu)}});
#ifdef _WIN32
        auto hwnd=SDL_GetPointerProperty(SDL_GetWindowProperties(app->display->window),SDL_PROP_WINDOW_WIN32_HWND_POINTER,nullptr);
        app->event({{"event","window_handle"},{"handle",reinterpret_cast<uintptr_t>(hwnd)}});
#endif
        app->reset();
        if(!app->channel) {
            const auto presentation=rt::FeatureMetadata(app->ctx).value("3d",rt::Json::object()).value("presentation",rt::Json::object());
            if(!presentation.empty())
                app->command({{"command","render_preferences"},{"play_fps",presentation.value("fps",60)},{"vsync",presentation.value("vsync",true)}});
        }
        if(!app->audio_capture.empty()) rt::BeginAudioCapture(app->ctx,std::filesystem::u8path(app->audio_capture));
        if(!app->channel) app->start(); else app->state();
        app->last_sample=app->previous=SDL_GetTicksNS();
        return SDL_APP_CONTINUE;
    } catch(const std::exception& e) { return report_app_failure(e); }
}
SDL_AppResult SDL_AppEvent(void* state,SDL_Event* event) {
    auto& a=*static_cast<App*>(state);
    try {
        if(event->type==SDL_EVENT_QUIT || (event->type==SDL_EVENT_WINDOW_CLOSE_REQUESTED &&
            event->window.windowID==SDL_GetWindowID(a.display->window))) {
            a.quit=true; a.release_cursor(); return SDL_APP_CONTINUE;
        }
        if(a.quit || a.ctx.quit_requested) return SDL_APP_CONTINUE;
        if(a.trace_walk) {
            if(event->type==SDL_EVENT_WINDOW_FOCUS_GAINED) a.walk_sample("focus_gained");
            if(event->type==SDL_EVENT_WINDOW_FOCUS_LOST) a.walk_sample("focus_lost");
            if((event->type==SDL_EVENT_KEY_DOWN || event->type==SDL_EVENT_KEY_UP) &&
               event->key.scancode==SDL_SCANCODE_W && !event->key.repeat)
                a.walk_sample(event->type==SDL_EVENT_KEY_DOWN ? "down" : "up");
        }
        if((event->type>=SDL_EVENT_WINDOW_FIRST && event->type<=SDL_EVENT_WINDOW_LAST) ||
           (event->type>=SDL_EVENT_KEY_DOWN && event->type<=SDL_EVENT_KEY_UP) ||
           (event->type>=SDL_EVENT_MOUSE_MOTION && event->type<=SDL_EVENT_MOUSE_WHEEL))
            a.redraw=true;
        if(a.display->gizmo && a.display->gizmo->active()) {
            auto mapped=*event;
            if(mapped.type==SDL_EVENT_MOUSE_BUTTON_DOWN || mapped.type==SDL_EVENT_MOUSE_BUTTON_UP) {
                if(mapped.button.button==a.select_button) mapped.button.button=SDL_BUTTON_LEFT;
                else if(mapped.button.button==SDL_BUTTON_LEFT) mapped.button.button=a.select_button;
            }
            a.display->gizmo->input(mapped);
        }

        if(a.game_menu && event->type==SDL_EVENT_KEY_DOWN && !event->key.repeat &&
           event->key.key==SDLK_F10 && !a.replay_enabled && !a.ui_replay_enabled) {
            a.show_game_menu();
            return SDL_APP_CONTINUE;
        }
        if(event->type==SDL_EVENT_MOUSE_BUTTON_DOWN && a.channel) {
#ifdef _WIN32
            // Qt embeds a foreign child HWND; SDL's top-level activation cannot focus it.
            auto hwnd=static_cast<HWND>(SDL_GetPointerProperty(SDL_GetWindowProperties(a.display->window),SDL_PROP_WINDOW_WIN32_HWND_POINTER,nullptr));
            SetFocus(hwnd);
#else
            SDL_RaiseWindow(a.display->window);
#endif
        }
        if(a.running && a.supports_settings && !a.replay_enabled && !a.ui_replay_enabled) {
            const bool key=event->type==SDL_EVENT_KEY_DOWN || event->type==SDL_EVENT_KEY_UP;
            if(key && (event->key.key==SDLK_TAB || (event->key.key==SDLK_ESCAPE && a.settings_open()))) {
                if(event->type==SDL_EVENT_KEY_DOWN && !event->key.repeat) a.toggle_settings();
                return SDL_APP_CONTINUE;
            }
            if(a.settings_open()) {
                a.display->play_settings->input(*event);
                return SDL_APP_CONTINUE;
            }
        }
        if(a.gamepads) {
            a.gamepads->sync(a.running && !a.cursor_released && a.input_focus(),a.pending_input);
            a.gamepads->event(*event,a.running,a.pending_input);
        }
        if(event->type==SDL_EVENT_MOUSE_BUTTON_DOWN) { a.cursor_released=false; a.sync_cursor(); }
        if(a.editing && !a.running && a.channel && event->type==SDL_EVENT_MOUSE_BUTTON_DOWN &&
           event->button.button==a.select_button) {
            int w=1,h=1; SDL_GetWindowSize(a.display->window,&w,&h);
            const double x=event->button.x/std::max(1,w),y=event->button.y/std::max(1,h);
            if(a.display->gizmo && a.display->gizmo->active()) a.pending_pick=glm::dvec2(x,y);
            else a.pick(x,y);
        }
        if(event->type==SDL_EVENT_KEY_DOWN && event->key.key==SDLK_ESCAPE && a.channel) {
            if(a.display->gizmo) a.display->gizmo->cancel(a.ctx);
            a.cursor_released=true; a.release_cursor();
            rt::ClearUiInput(a.ctx);
            a.pending_input.push_back({});
            a.event({{"event","release_focus"}});
            return SDL_APP_CONTINUE;
        }
        if(event->type==SDL_EVENT_MOUSE_BUTTON_UP && event->button.button==a.pan_button) a.pan_pointer.reset();
        if(event->type==SDL_EVENT_WINDOW_FOCUS_LOST) { a.pan_pointer.reset(); a.release_cursor(); rt::ClearUiInput(a.ctx); }
        const bool relative=SDL_GetWindowRelativeMouseMode(a.display->window);
        const bool pointer=event->type==SDL_EVENT_MOUSE_MOTION || event->type==SDL_EVENT_MOUSE_WHEEL ||
            event->type==SDL_EVENT_MOUSE_BUTTON_DOWN || event->type==SDL_EVENT_MOUSE_BUTTON_UP;
        const bool ui_propagate=(!a.running || a.ui_replay_enabled || (relative && pointer)) ? true : rt::ProcessUiInput(a.ctx,*event);
        if(!a.replay_enabled && a.running && (!a.ctx.input.cursor_locked || (relative && a.input_focus()))) {
            // Position remains readable over UI; consumed gestures do not move gameplay.
            if(event->type==SDL_EVENT_MOUSE_MOTION) {
                const auto& m=event->motion;
                a.pending_input.push_back(ui_propagate ? rt::InputEvent::Motion(m.x,m.y,m.xrel,m.yrel) : rt::InputEvent::Position(m.x,m.y));
            } else if(event->type==SDL_EVENT_MOUSE_BUTTON_DOWN || event->type==SDL_EVENT_MOUSE_BUTTON_UP)
                a.pending_input.push_back(rt::InputEvent::Position(event->button.x,event->button.y));
            else if(event->type==SDL_EVENT_MOUSE_WHEEL) {
                a.pending_input.push_back(rt::InputEvent::Position(event->wheel.mouse_x,event->wheel.mouse_y));
                if(ui_propagate) {
                    const double direction=event->wheel.direction==SDL_MOUSEWHEEL_FLIPPED ? -1 : 1;
                    a.pending_input.push_back(rt::InputEvent::Wheel(event->wheel.x*direction,event->wheel.y*direction));
                }
            }
            if(a.pending_input.size()>100000) throw std::runtime_error("Input event queue exceeded 100000 events");
        }
        if(!ui_propagate && (event->type==SDL_EVENT_KEY_DOWN || event->type==SDL_EVENT_MOUSE_BUTTON_DOWN)) {
            a.pending_input.push_back({});
        }
        const bool release=event->type==SDL_EVENT_KEY_UP || event->type==SDL_EVENT_MOUSE_BUTTON_UP;
        if(!a.replay_enabled && a.running && (ui_propagate || release)) {
            if(event->type==SDL_EVENT_WINDOW_FOCUS_LOST) a.pending_input.push_back({});
            else if((event->type==SDL_EVENT_KEY_DOWN || event->type==SDL_EVENT_KEY_UP) && !event->key.repeat) {
                // Empty input names are reserved for release-all. A system key
                // with no SDL name must not cancel a movement key held alongside it.
                const auto scan=event->key.scancode;
                std::string key=SDL_GetKeyName(scan==SDL_SCANCODE_UNKNOWN ? event->key.key :
                                               SDL_GetKeyFromScancode(scan,SDL_KMOD_NONE,false));
                if(!rt::IsInputButton(key)) key=SDL_GetScancodeName(scan);
                if(rt::IsInputButton(key)) a.pending_input.push_back({key,event->type==SDL_EVENT_KEY_DOWN});
            } else if(event->type==SDL_EVENT_MOUSE_BUTTON_DOWN || event->type==SDL_EVENT_MOUSE_BUTTON_UP) {
                const std::map<Uint8,std::string> names={{SDL_BUTTON_LEFT,"MouseLeft"},{SDL_BUTTON_RIGHT,"MouseRight"},
                    {SDL_BUTTON_MIDDLE,"MouseMiddle"},{SDL_BUTTON_X1,"MouseX1"},{SDL_BUTTON_X2,"MouseX2"}};
                auto it=names.find(event->button.button);
                if(it!=names.end()) a.pending_input.push_back({it->second,event->type==SDL_EVENT_MOUSE_BUTTON_DOWN});
            }
            if(a.pending_input.size()>100000) throw std::runtime_error("Input event queue exceeded 100000 events");
        }
        if(ui_propagate && !a.replay_enabled && !a.display->uses_game_camera(a.ctx)) {
            auto& view=*a.display;
            const bool editor=a.editing && !a.running;
            int w=1,h=1;
            SDL_GetWindowSize(view.window,&w,&h);
            w=std::max(w,1); h=std::max(h,1);
            if(editor && event->type==SDL_EVENT_MOUSE_BUTTON_DOWN && event->button.button==a.pan_button) {
                const auto anchor=view.navigation_anchor(a.ctx,event->button.x/w,event->button.y/h);
                a.pan_pointer=glm::dvec2(event->button.x/w,event->button.y/h);
                a.zoom_pointer=*a.pan_pointer;
                a.dragging_zoom=(SDL_GetModState()&a.zoom_modifier)!=0;
                a.pan_depth=std::max(.01,view.distance-glm::dot(anchor-view.target,view.orbit_back()));
            }
            if(event->type==SDL_EVENT_MOUSE_MOTION) {
                const auto& m=event->motion;
                if(editor && a.pan_pointer && (m.state&SDL_BUTTON_MASK(a.pan_button))) {
                    glm::dvec2 position{m.x/w,m.y/h};
                    auto delta=position-*a.pan_pointer;
                    if(a.dragging_zoom)
                        view.zoom(a.ctx,a.zoom_pointer.x,a.zoom_pointer.y,-delta.y*20,a.cursor_zoom);
                    else view.pan(delta.x,delta.y,a.pan_depth);
                    a.pan_pointer=position;
                }
                else if(!view.flat_view && (m.state&SDL_BUTTON_MASK(editor?a.orbit_button:SDL_BUTTON_RIGHT))) {
                    view.yaw+=m.xrel*(editor && a.invert_x?-.3:.3);
                    view.pitch=std::clamp(view.pitch+m.yrel*(editor && a.invert_y?-.3:.3),-85.,85.);
                }
            }
            if(event->type==SDL_EVENT_MOUSE_WHEEL) {
                const auto& scroll=event->wheel;
                double steps=scroll.y*(scroll.direction==SDL_MOUSEWHEEL_FLIPPED?-1:1);
                view.zoom(a.ctx,scroll.mouse_x/w,scroll.mouse_y/h,editor && a.reverse_wheel?-steps:steps,
                          editor && a.cursor_zoom);
            }
        }
        return SDL_APP_CONTINUE;
    } catch(const std::exception& e) { return report_app_failure(e); }
}
SDL_AppResult SDL_AppIterate(void* state) {
    auto& a=*static_cast<App*>(state);
    try {
        if(a.channel) a.debugger.receive(*a.channel);
        while(!a.debugger.commands.empty()) {
            auto message=a.debugger.pop();
            try { a.command(message); }
            catch(const std::exception& e) { rt::CancelGamePersistence(a.ctx); rt::CancelSceneChange(a.ctx); a.event({{"event","node_error"},{"node",a.ctx.current_node},
                {"message",e.what()},{"id",message.value("id",0)},{"command",message.value("command",std::string())}}); }
            if(a.quit || a.ctx.quit_requested) break;
        }
        if(a.quit || a.ctx.quit_requested) return a.finish();
        uint64_t now=SDL_GetTicksNS();
        const bool waiting_for_input=a.channel && !a.running && !a.redraw;
        const auto host_fps=a.display->play_settings?unsigned(a.display->play_settings->fps):a.play_fps;
        const auto play_fps=a.ctx.frame_rate_limit ? a.ctx.frame_rate_limit : host_fps;
        const auto frame_ns=1000000000ULL/std::max(1u,a.running?play_fps:a.edit_fps);
        const bool paced=!a.limit || a.lan;
        const auto interval_ns=now-a.last_render;
        // Keep small timer overruns from accumulating at every frame. Drop
        // missed deadlines after a stall, pause or a large frame-rate change.
        const auto tolerance=frame_ns/8;
        const auto wait_ns=frame_ns-(a.running && a.wake_lag<tolerance ? a.wake_lag : 0);
        if(paced && (waiting_for_input || interval_ns<wait_ns)) {
            a.report_metrics(now);
            if(waiting_for_input) SDL_Delay(8);
            else {
                // Poll events during long waits without waking every millisecond.
                const Uint64 remaining=wait_ns-interval_ns;
                SDL_DelayNS(std::min<Uint64>(remaining,4*SDL_NS_PER_MS));
            }
            return SDL_APP_CONTINUE;
        }
        a.wake_lag=paced && a.running && interval_ns<wait_ns+tolerance ? interval_ns-wait_ns : 0;
        a.last_render=now;
        a.redraw=false;
        const double elapsed=a.limit ? 1.0/60 : double(now-a.previous)/1e9;
        a.previous=now;
        if(a.running) {
            try {
                if(a.gamepads && !a.settings_open()) a.gamepads->sync(!a.cursor_released && a.input_focus(),a.pending_input);
                a.sync_cursor(); a.update(elapsed);
            }
            catch(const std::exception& e) {
                rt::CancelGamePersistence(a.ctx); rt::CancelSceneChange(a.ctx);
                if(!a.capture_frames.empty()) throw;
                a.running=false; a.release_cursor(); rt::PauseAudioOutput(a.ctx,true);
                a.event({{"event","node_error"},{"node",a.ctx.current_node},{"message",e.what()}}); a.state();
            }
        }
        const bool last_frame=a.ctx.quit_requested || (a.limit && a.rendered+1>=a.limit);
        if(!a.capture_frames.empty())
            a.display->screenshot(a.capture_frames/(std::to_string(a.rendered)+".bmp"));
        else if(last_frame) return a.finish();
        while(a.log_offset<a.ctx.logs.size()) a.event({{"event","log"},{"message",a.ctx.logs[a.log_offset++]}});
        const auto render_start=a.trace_streaming ? SDL_GetTicksNS() : 0;
        a.display->render(a.ctx,{},{},a.show_hud()); ++a.rendered; ++a.sample_frames;
        if(!a.capture_frames.empty() && a.display->completed_capture.empty())
            throw std::runtime_error("Cannot capture replay frame");
        if(auto& panel=a.display->play_settings;panel && panel->open) {
            if(panel->presentation_changed) {
                a.set_vsync(panel->vsync);
                panel->vsync=a.current_vsync;
                rt::PauseAudioOutput(a.ctx,a.audio_muted() || !a.running);
                panel->presentation_changed=false;
            }
            if(panel->close_requested) a.toggle_settings();
        }
        const auto rendered_at=SDL_GetTicksNS();
        const auto staged_before=a.display->staged_bytes;
        if(a.running && a.upload_budget && !last_frame && rendered_at-now<frame_ns/2) {
            a.prefetch.stage_one([&](const std::string& path,const rt::MeshData& mesh) {
                return a.display->stage_mesh(path,mesh,a.cache_budget,a.upload_budget);
            });
        }
        const auto finished_at=a.upload_budget ? SDL_GetTicksNS() : rendered_at;
        a.render_ms=double(finished_at-now)/1e6;
        if(a.trace_streaming && rt::StreamsMeshes(a.ctx))
            a.event({{"event","stream_frame"},{"frame",a.ctx.frame},{"host_ms",a.render_ms},
                     {"acquire_ms",a.display->acquire_ns/1e6},{"submit_ms",a.display->submit_ns/1e6},
                     {"encode_ms",(rendered_at-render_start-a.display->acquire_ns-a.display->submit_ns)/1e6},
                     {"interval_ms",interval_ns/1e6},{"stage_ms",(finished_at-rendered_at)/1e6},
                     {"stage_bytes",a.display->staged_bytes-staged_before},
                     {"staged_bytes",a.display->staged_bytes},{"cached_mesh_bytes",a.display->cached_mesh_bytes}});
        if(a.pending_pick) {
            if(a.editing && (!a.display->gizmo || !a.display->gizmo->over))
                a.pick(a.pending_pick->x,a.pending_pick->y);
            a.pending_pick.reset();
        }
        if(a.display->gizmo && !a.display->gizmo->result.is_null()) {
            a.event(a.display->gizmo->result);
            a.display->gizmo->result=nullptr;
        }
        if(!a.display->completed_passes.is_null()) {
            a.event(a.display->completed_passes);
            a.display->completed_passes=nullptr;
        }
        if(!a.display->completed_capture.empty()) {
            auto path=a.display->completed_capture.u8string();
            a.event({{"event","capture_done"},{"path",std::string(path.begin(),path.end())},
                     {"width",a.display->width},{"height",a.display->height}});
            a.display->completed_capture.clear();
        }
        if(last_frame) return a.finish();
        a.report_metrics(SDL_GetTicksNS());
        return SDL_APP_CONTINUE;
    } catch(const std::exception& e) { return report_app_failure(e); }
    catch(const rt::DebugInterrupt& interrupt) {
        try {
            a.command(interrupt.command);
            return a.quit?a.finish():SDL_APP_CONTINUE;
        } catch(const std::exception& error) { return report_app_failure(error); }
    }
}
void SDL_AppQuit(void* state,SDL_AppResult) { delete static_cast<App*>(state); }
