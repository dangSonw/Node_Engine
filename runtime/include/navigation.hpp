#pragma once
#include "values.hpp"
namespace rt {
struct NavigationCrowd;
struct Ctx;
Vec3 WorldToParentPosition(Ctx&,EntityRef,Vec3);
bool AddNavAgent(Ctx&,EntityRef,double,double);
bool NavMoveTo(Ctx&,EntityRef,Vec3);
bool NavPatrol(Ctx&,EntityRef,Array<Vec3>);
void RemoveNavAgent(Ctx&,EntityRef);
void AdvanceNavCrowd(Ctx&);
}
