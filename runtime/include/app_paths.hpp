#pragma once
#include <SDL3/SDL.h>
#include <filesystem>
namespace rt {
inline std::filesystem::path RuntimeDataRoot() {
#ifdef __ANDROID__
    return std::filesystem::u8path(SDL_GetAndroidInternalStoragePath())/"nodeengine-project";
#else
    return std::filesystem::u8path(SDL_GetBasePath());
#endif
}
}
