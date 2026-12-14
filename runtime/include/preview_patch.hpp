#pragma once
#include "values.hpp"
struct SDL_Window;
namespace Rml { class RenderInterface; }
namespace rt {
struct Ctx;
bool PatchPreviewVisuals(Ctx&,const Json& previous,const Json& next);
bool PatchPreviewProgram(Ctx&,const Json&,Rml::RenderInterface*,SDL_Window*);
}
