#pragma once
#include "values.hpp"
struct SDL_Window;
namespace Rml { class RenderInterface; }
namespace rt {
struct Ctx;
bool PatchPreviewProgram(Ctx&,const Json&,Rml::RenderInterface*,SDL_Window*);
}
