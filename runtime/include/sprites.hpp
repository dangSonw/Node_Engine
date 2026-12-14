#pragma once
#include "values.hpp"
namespace rt {
struct Ctx;
using SpriteLibrary = std::map<std::string,Json>;
struct SpriteEffects {
    double cool=0, glow=0, point_gain=1;
    bool ink=false;
    Vec2 displacement{0}, frequency{0};
    double phase=0, edge=0;
    void validate() const;
    bool operator==(const SpriteEffects&) const = default;
};
struct SpriteBinding {
    std::string asset;
    std::int64_t frame=0;
    bool flip_x=false, flip_y=false;
    SpriteEffects effects{};
    bool operator==(const SpriteBinding&) const = default;
};
SpriteLibrary ReadSpriteAssets(const Json&);
void MergeSpriteAssets(SpriteLibrary&,const Json&);
SpriteBinding ReadSpriteBinding(const Json&,const SpriteLibrary&);
Json SpriteBindingJson(const SpriteBinding&);
Json SpriteAssets(const Ctx&);
bool SpriteExists(const Ctx&,std::string);
void SetSprite(Ctx&,EntityRef,std::string);
void ClearSprite(Ctx&,EntityRef);
std::string GetSprite(Ctx&,EntityRef);
void SetSpriteFrame(Ctx&,EntityRef,std::int64_t);
std::int64_t GetSpriteFrame(Ctx&,EntityRef);
std::int64_t GetSpriteFrameCount(Ctx&,EntityRef);
void SetSpriteFlip(Ctx&,EntityRef,bool,bool);
void SetSpriteLighting(Ctx&,EntityRef,double,double,double,bool);
void SetSpriteWave(Ctx&,EntityRef,Vec2,Vec2,double,double);
bool GetSpriteFlipX(Ctx&,EntityRef);
bool GetSpriteFlipY(Ctx&,EntityRef);
}
