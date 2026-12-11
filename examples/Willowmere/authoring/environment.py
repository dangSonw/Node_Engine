"""Bake a sunrise sky and its filtered lighting into the native probe format."""
from pathlib import Path
import numpy as np
from PySide6.QtGui import QImage
from editor.core.environment import directions, convolve

def bake_sky(root: Path):
    width=512
    d=directions(width,width//2)
    up=np.maximum(d[...,1:2],0)
    sun=np.array([.345,.225,-1.]);sun/=np.linalg.norm(sun)
    dist=np.linalg.norm(d-sun,axis=-1,keepdims=True)
    horizon=np.array([.95,.73,.50]); zenith=np.array([.16,.43,.67])
    rgb=zenith+(horizon-zenith)*np.exp(-4*up)
    u=d[...,0]/(.19+up[...,0]); v=d[...,2]/(.19+up[...,0])
    filaments=np.sin(6*u+4*v+1.5*np.sin(4*v))*.36+np.sin(11*v-3*u)*.25+np.sin(22*v+7*u)*.13
    cloud=(np.clip((filaments-.02)*1.2,0,.56)*np.clip(up[...,0]*5,0,1))[...,None]
    rgb=rgb*(1-cloud)+np.array([.95,.84,.73])*cloud
    rgb+=np.exp(-10*dist)*[.18,.14,.08]+np.exp(-47*dist)*[.15,.14,.10]
    disk=np.clip((.029-dist)*120,0,1)
    rgb=rgb*(1-disk)+disk*[1,.98,.86]
    sky=np.clip(rgb,0,1)
    sky=np.where(d[...,1:2]<-.02,[.32,.37,.28],sky)
    # EnvironmentUV expects sky, five specular levels and one diffuse level.
    # Low-frequency layers are filtered at lower resolution then resampled.
    from editor.core.environment import sample
    small=directions(96,48)
    rough=[sample(convolve(sky,small,r),d) for r in (.25,.5,.75,1.,None)]
    atlas=np.concatenate([sky,sky,*rough])
    pixels=np.ascontiguousarray(np.uint8(np.rint(255*np.clip(atlas,0,1))))
    h,w=pixels.shape[:2]
    dest=root/'assets/lighting/sunrise.png'
    dest.parent.mkdir(parents=True,exist_ok=True)
    if not QImage(pixels.data,w,h,pixels.strides[0],QImage.Format_RGB888).save(str(dest)):
        raise OSError(dest)
    return dict(atlas='assets/lighting/sunrise.png',position=[0,2,0],scale=1.,intensity=1.,visible=True)
