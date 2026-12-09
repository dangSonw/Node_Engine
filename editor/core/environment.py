"""Bake a lat-long sky, static reflection probe, GGX levels and diffuse irradiance."""
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np
from PySide6.QtGui import QImage
from .mesh_bake import read_geometry, world_transform


def directions(width,height):
    u,v=np.meshgrid((np.arange(width)+.5)/width,(np.arange(height)+.5)/height)
    phi=(u-.5)*2*np.pi
    return np.stack([np.sin(np.pi*v)*np.cos(phi),np.cos(np.pi*v),np.sin(np.pi*v)*np.sin(phi)],axis=-1)


def sample(image,direction):
    h,w=image.shape[:2]
    x=(np.arctan2(direction[...,2],direction[...,0])/(2*np.pi)+.5)*w-.5
    y=np.clip(np.arccos(np.clip(direction[...,1],-1,1))/np.pi*h-.5,0,h-1)
    ix=np.floor(x).astype(int);iy=np.floor(y).astype(int)
    fx=(x-ix)[...,None];fy=(y-iy)[...,None]
    a=image[iy,ix%w]*(1-fx)+image[iy,(ix+1)%w]*fx
    b=image[np.minimum(iy+1,h-1),ix%w]*(1-fx)+image[np.minimum(iy+1,h-1),(ix+1)%w]*fx
    return a*(1-fy)+b*fy


def convolve(image,normal,roughness):
    # Cosine-weighted diffuse or GGX half-vector sampling with V = R.
    helper=np.zeros_like(normal);helper[...,1]=1
    helper[np.abs(normal[...,1])>.99]=[1,0,0]
    tangent=np.cross(helper,normal)
    tangent/=np.linalg.norm(tangent,axis=-1,keepdims=True)
    bitangent=np.cross(normal,tangent)
    result=np.zeros_like(normal);weight=np.zeros(normal.shape[:2])
    for i in range(64):
        u=(i+.5)/64
        phi=2*np.pi*int(f'{i:06b}'[::-1],2)/64
        z=np.sqrt(1-u) if roughness is None else np.sqrt((1-u)/(1+(roughness**4-1)*u))
        local=np.sqrt(1-z*z)*(np.cos(phi)*tangent+np.sin(phi)*bitangent)+z*normal
        direction=local if roughness is None else 2*z*local-normal
        w=1. if roughness is None else np.maximum(np.sum(normal*direction,axis=-1),0)
        result+=sample(image,direction)*np.broadcast_to(w,weight.shape)[...,None]
        weight+=w
    return result/np.maximum(weight[...,None],1e-8)


def bake_probe(root,scene,position,panorama=None,width=128):
    if width not in (64,128,256):
        raise ValueError('Probe width must be 64, 128 or 256.')
    origin=np.asarray(position,dtype=float)
    if origin.shape!=(3,) or not np.isfinite(origin).all():
        raise ValueError('Choose a finite world position.')
    rays=directions(width,width//2)
    sun=np.array([.35,.78,-.52]);sun/=np.linalg.norm(sun)
    if panorama:
        picture=QImage(str(panorama)).convertToFormat(QImage.Format_RGBA8888)
        if picture.isNull():
            raise ValueError('Cannot read the equirectangular panorama.')
        source=np.frombuffer(picture.constBits(),dtype=np.uint8).reshape(picture.height(),picture.width(),4)[...,:3]/255.
        sky=sample(np.where(source<=.04045,source/12.92,((source+.055)/1.055)**2.4),rays)
    else:
        t=np.clip(rays[...,1],0,1)[...,None]
        sky=np.array([.62,.72,.82])*(1-t)+np.array([.085,.25,.56])*t
        sky[rays[...,1]<0]=[.16,.19,.21]
        sky+=np.maximum(rays@sun,0)[...,None]**320*np.array([9.,7.,4.])
    probe=sky.reshape(-1,3).copy()
    flat=rays.reshape(-1,3);closest=np.full(len(flat),np.inf)
    assets={m['id']:m for m in scene.get('material_assets',[])}
    by_id={e['id']:e for e in scene['entities']}
    for item in scene['entities']:
        if not item.get('mesh') or item.get('visible') is False:
            continue
        parent=item
        while parent is not None and parent.get('active',True):
            parent=by_id.get(parent.get('parent'))
        if parent is not None:
            continue
        mesh=read_geometry(root,item)
        mesh.apply_transform(world_transform(scene,item))
        binding=item.get('material',{})
        rgb=binding.get('overrides',{}).get('color',assets.get(binding.get('asset'),{}).get('color',[.65,.65,.65]))
        for start in range(0,len(flat),512):
            dirs=flat[start:start+512]
            pos,ray,face=mesh.ray.intersects_location(np.broadcast_to(origin,dirs.shape),dirs,multiple_hits=False)
            if not len(ray):
                continue
            ray=ray+start
            dist=np.linalg.norm(pos-origin,axis=1)
            visible=dist<closest[ray]
            indices=ray[visible]
            closest[indices]=dist[visible]
            shade=.25+.75*np.maximum(mesh.face_normals[face[visible]]@sun,0)
            probe[indices]=shade[:,None]*rgb
    probe=probe.reshape(sky.shape)
    atlas=np.concatenate([sky,probe,*[convolve(probe,rays,r) for r in (.25,.5,.75,1.)],convolve(probe,rays,None)])
    # PNG sRGB transfer. SDL's sRGB sampler decodes to linear before scaling.
    scale=max(1.,float(atlas.max()))
    linear=np.clip(atlas/scale,0,1)
    rgb=np.rint(255*np.where(linear<=.0031308,12.92*linear,1.055*linear**(1/2.4)-.055)).astype(np.uint8)
    h,w=rgb.shape[:2]
    picture=QImage(rgb.data,w,h,rgb.strides[0],QImage.Format_RGB888)
    name=hashlib.sha256(rgb.tobytes()).hexdigest()[:24]+'.png'
    dest=Path(root)/'assets'/'lighting'/name
    dest.parent.mkdir(parents=True,exist_ok=True)
    if not dest.exists():
        with NamedTemporaryFile(dir=dest.parent,delete=False) as stream:
            tmp=Path(stream.name)
        try:
            if not picture.save(str(tmp),'PNG'):
                raise OSError('Cannot write the reflection atlas.')
            os.replace(tmp,dest)
        finally:
            tmp.unlink(missing_ok=True)
    return dict(atlas=dest.relative_to(root).as_posix(),scale=scale,position=list(map(float,origin)),
                intensity=1.,visible=True)
