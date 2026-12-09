"""Seeded height fields, slope-aware scatter and vertex-painted biomes."""
from math import atan,degrees,floor,hypot
from random import Random
from PySide6.QtCore import QSize
from PySide6.QtGui import QImageReader,QVector3D as V
from .profile_mesh import indexed_mesh


def height_field(seed,steps,amplitude,image=None):
    if not 2<=steps<=192 or not 0<=amplitude<=1000:
        raise ValueError('Terrain resolution must be 2–192 and height must be 0–1000.')
    if image:
        reader=QImageReader(str(image))
        size=reader.size()
        if not size.isValid() or size.width()*size.height()>64_000_000:
            raise ValueError('Choose a readable heightmap up to 64 megapixels.')
        reader.setScaledSize(QSize(steps+1,steps+1))
        picture=reader.read()
        if picture.isNull(): raise ValueError(reader.errorString())
        return [[picture.pixelColor(x,z).lightnessF()*amplitude for x in range(steps+1)] for z in range(steps+1)]
    random=Random(seed); octaves=[]
    for frequency in (2,4,8,16):
        octaves.append((frequency,[[random.random() for _ in range(frequency+1)] for _ in range(frequency+1)]))
    def sample(x,z):
        result=0.
        for level,(frequency,values) in enumerate(octaves):
            u,v=x/steps*frequency,z/steps*frequency
            i,j=min(floor(u),frequency-1),min(floor(v),frequency-1)
            a,b=u-i,v-j
            a=a*a*(3-2*a); b=b*b*(3-2*b)
            low=values[j][i]*(1-a)+values[j][i+1]*a
            high=values[j+1][i]*(1-a)+values[j+1][i+1]*a
            result+=((1-b)*low+b*high)*(.5**level)
        return amplitude*result/1.875
    return [[sample(x,z) for x in range(steps+1)] for z in range(steps+1)]


BIOMES={
    'Meadow':((.08,.24,.1),(.23,.39,.13),(.42,.38,.31)),
    'Alpine':((.11,.2,.17),(.34,.36,.37),(.83,.88,.91)),
    'Desert':((.33,.18,.08),(.66,.42,.19),(.88,.68,.39)),
}


def terrain_mesh(seed,size,height,steps,biome,count=0,slope_limit=30,image=None):
    if not 0<size<=10000 or not 0<=count<=1024 or not 0<=slope_limit<=90 or biome not in BIOMES:
        raise ValueError('Invalid terrain extent, biome or scatter settings.')
    heights=height_field(seed,steps,height,image)
    stride=steps+1; cell=size/steps
    vertices=[]; uv=[]; faces=[]; colors=[]
    palette=BIOMES[biome]
    for z,row in enumerate(heights):
        for x,y in enumerate(row):
            vertices.append(V(x*cell-size/2,y,z*cell-size/2))
            uv.append((x/steps,z/steps))
            t=min(2,max(0,2*y/max(height,1e-9)))
            a=min(1,int(t)); mix=t-a
            colors.append(tuple(k*(1-mix)+l*mix for k,l in zip(palette[a],palette[a+1])))
            if x<steps and z<steps:
                i=z*stride+x
                faces.extend((i,i+stride,i+stride+1,i,i+stride+1,i+1))
    model=indexed_mesh('Terrain',vertices,uv,faces,colors)
    model['asset']['extras']={'seed':seed,'size':size,'height':height,'grid':steps,'biome':biome}
    scatter=[]; rng=Random(seed)
    for _ in range(count*16):
        if len(scatter)==count: break
        x,z=rng.random()*steps,rng.random()*steps
        i,j=int(x),int(z); u,v=x-i,z-j
        a,b=heights[j][i],heights[j][i+1]
        c,d=heights[j+1][i],heights[j+1][i+1]
        dx,dz=(d-c,c-a) if v>=u else (b-a,d-b)
        if degrees(atan(hypot(dx,dz)/cell))<=slope_limit:
            scatter.append(([x*cell-size/2,a+u*dx+v*dz,z*cell-size/2],rng.uniform(0,360)))
    return model,scatter
