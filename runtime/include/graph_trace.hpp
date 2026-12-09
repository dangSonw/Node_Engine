#pragma once
#include "runtime.hpp"

namespace rt {
struct Ctx;
// The editor interpreter runs on the SDL main thread. The headless and
// standalone hosts leave the observer empty.
inline thread_local std::function<void(Ctx&,const char*)> graph_trace;
inline void TraceTick(Ctx& ctx,const std::string& node,const char* kind="node") {
    Tick(ctx,node);
    if(graph_trace) graph_trace(ctx,kind);
}
}
