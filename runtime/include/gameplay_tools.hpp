#pragma once
#include "values.hpp"

namespace rt {
struct Ctx;
void FirstPersonRig(Ctx&,EntityRef,EntityRef,Vec3,double,double,double,double);
void ThirdPersonRig(Ctx&,EntityRef,EntityRef,Vec3,double,double,double,double,double);
void OrbitCameraRig(Ctx&,EntityRef,EntityRef,Vec3,double,double,double,double,double);
EntityRef NearestInteractable(Ctx&,EntityRef,std::string,double,bool);
Array<EntityRef> SensorOccupants(Ctx&,EntityRef,double,std::string,std::int64_t);
bool CollectPickup(Ctx&,EntityRef,EntityRef,std::string,std::int64_t,double);
void SetDoorOpen(Ctx&,EntityRef,Vec3,double,bool);
bool TryCooldown(Ctx&,EntityRef,std::string,double);
EntityRef AcquirePooledPrefab(Ctx&,std::string,std::string,Vec3,std::int64_t);
void ReleasePooledPrefab(Ctx&,EntityRef,std::string);
void MarkCheckpoint(Ctx&,EntityRef,EntityRef);
bool ReturnToCheckpoint(Ctx&,EntityRef);
void PlayMotionTimeline(Ctx&,EntityRef,std::string,double,bool);
double MotionProgress(Ctx&,EntityRef,std::string);
void CancelMotionTimeline(Ctx&,EntityRef,std::string);
Vec3 MotionSpline(Array<Vec3>,double);
void TweenTransform(Ctx&,EntityRef,Vec3,Vec3,Vec3,Vec3,Vec3,Vec3,double);
void FollowMotionSpline(Ctx&,EntityRef,Array<Vec3>,double);
void DriveMovingPlatform(Ctx&,EntityRef,Array<Vec3>,double,Vec3,double);
}
