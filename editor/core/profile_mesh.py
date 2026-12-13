"""Bake profile extrusions, spline sweeps and surfaces of revolution to glTF."""
from math import cos,isfinite,sin,tau
from PySide6.QtGui import QVector3D as V, QQuaternion
from .assets import model_document
from .primitives import _mesh_file, mesh_document
from .projects import project_child
from .scene import asset_path


def points(values,dim,minimum=2):
    if not isinstance(values,list) or not minimum<=len(values)<=128:
        raise ValueError(f'Enter {minimum}–128 points.')
    result=[]
    for p in values:
        if not isinstance(p,(tuple,list)) or len(p)!=dim or not all(
            type(a) in (float,int) and abs(a)<=10000 and isfinite(a) for a in p):
            raise ValueError(f'Each point needs {dim} finite coordinates in ±10000.')
        if result and tuple(p)==result[-1]: raise ValueError('Adjacent points must differ.')
        result.append(tuple(p))
    return result


def area2(a,b,c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def polygon(profile):
    ring=points(profile,2,3)
    if ring[0]==ring[-1]: ring.pop()
    if len(set(ring))!=len(ring): raise ValueError('Profile vertices must be unique.')
    area=sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(ring,ring[1:]+ring[:1]))
    if abs(area)<1e-8: raise ValueError('Profile must enclose an area.')
    if area<0: ring.reverse()
    def intersects(a,b,c,d):
        if any(max(a[k],b[k])<min(c[k],d[k]) or max(c[k],d[k])<min(a[k],b[k]) for k in (0,1)):
            return False
        return area2(a,b,c)*area2(a,b,d)<=0 and area2(c,d,a)*area2(c,d,b)<=0
    edges=list(zip(ring,ring[1:]+ring[:1]))
    for i,(a,b) in enumerate(edges):
        for j in range(i+2,len(edges)):
            if (i,j)!=(0,len(edges)-1) and intersects(a,b,*edges[j]):
                raise ValueError('Profile edges must not cross.')
    pending=list(range(len(ring))); caps=[]
    while len(pending)>3:
        for k,i in enumerate(pending):
            l,r=pending[k-1],pending[(k+1)%len(pending)]
            a,b,c=ring[l],ring[i],ring[r]
            if area2(a,b,c)<=1e-9: continue
            if any(min(area2(a,b,ring[t]),area2(b,c,ring[t]),area2(c,a,ring[t]))>=-1e-9
                   for t in pending if t not in (l,i,r)): continue
            caps.extend((l,i,r)); pending.pop(k); break
        else: raise ValueError('Cannot triangulate the supplied profile.')
    return ring,caps+pending


def spline(control,subdivisions):
    nodes=[V(*p) for p in points(control,3)]
    result=[]
    for i in range(len(nodes)-1):
        a,b,c,d=nodes[max(0,i-1)],nodes[i],nodes[i+1],nodes[min(len(nodes)-1,i+2)]
        for j in range(subdivisions):
            t=j/subdivisions
            result.append(.5*(2*b+(-a+c)*t+(2*a-5*b+4*c-d)*t*t+(-a+3*b-3*c+d)*t*t*t))
    return [*result,nodes[-1]]


def indexed_mesh(name,vertices,uv,faces,colors=None):
    normals=[V() for _ in vertices]
    indices=[]
    for a,b,c in zip(faces[::3],faces[1::3],faces[2::3]):
        normal=V.crossProduct(vertices[b]-vertices[a],vertices[c]-vertices[a])
        if normal.lengthSquared()<1e-18: continue
        for i in (a,b,c): normals[i]+=normal
        indices.extend((a,b,c))
    if not indices: raise ValueError('The surface contains no triangles.')
    return mesh_document(name,[p.toTuple() for p in vertices],
                         [n.normalized().toTuple() if not n.isNull() else (0,1,0) for n in normals],
                         uv,indices,colors=colors)


def _prepare_profile(mode, profile, control, detail):
    """Validate authoring inputs without building the vertex and index buffers."""
    if type(detail) is not int or not 3 <= detail <= 64:
        raise ValueError('Use 3–64 subdivisions.')
    if mode == 'Revolve':
        section = points(profile, 2)
        if any(r < 0 for r, _ in section) or any(a[1] >= b[1] for a, b in zip(section, section[1:])):
            raise ValueError('Lathe radius must be nonnegative and heights must increase.')
        if not any(radius for radius, _ in section):
            raise ValueError('The surface contains no triangles.')
        return section, [], []
    if mode not in ('Sweep', 'Extrude'):
        raise ValueError('Unknown profile operation.')
    ring, cap = polygon(profile)
    if mode == 'Extrude':
        path = [V(*p) for p in points(control, 3)]
        if len(path) != 2:
            raise ValueError('Extrude uses exactly two path points.')
    else:
        path = spline(control, detail)
    if len(path) * len(ring) > 100000:
        raise ValueError('Reduce path subdivisions or profile points (100,000 vertex limit).')
    return ring, cap, path


def profile_settings(root, relative):
    """Load the original inputs from a project-local NodeEngine profile glTF."""
    asset_path(relative)
    if not relative.startswith('assets/') or not relative.lower().endswith('.gltf'):
        raise ValueError('Select a mesh created with Model from Profile.')
    source = project_child(root, relative)
    if not source.is_file() or source.stat().st_size > 8 * 1024 * 1024:
        raise ValueError('Profile mesh is missing or exceeds 8 MiB.')
    try:
        asset = model_document(source)['asset']
    except RecursionError as error:
        raise ValueError('Profile mesh JSON is too deeply nested.') from error
    settings = asset.get('extras')
    if asset.get('generator') != 'NodeEngine' or not isinstance(settings, dict):
        raise ValueError('Select a mesh created with Model from Profile.')
    mode = settings.get('operation')
    profile = settings.get('profile')
    control = settings.get('path')
    detail = settings.get('detail')
    if mode == 'Revolve':
        # The lathe has no path. Earlier callers could supply null for this field.
        if control is None:
            control = []
        elif control != []:
            points(control, 3)
    _prepare_profile(mode, profile, control, detail)
    return mode, profile, control, detail


def profile_mesh(mode,profile,control,detail=12):
    section, cap, path = _prepare_profile(mode, profile, control, detail)
    vertices=[]; uv=[]; faces=[]
    if mode=='Revolve':
        for j,(radius,height) in enumerate(section):
            for k in range(detail):
                theta=tau*k/detail
                vertices.append(V(radius*cos(theta),height,radius*sin(theta)))
                uv.append((k/detail,j/(len(section)-1)))
                if j:
                    a=(j-1)*detail+k; b=(j-1)*detail+(k+1)%detail
                    faces.extend((a,a+detail,b+detail,a,b+detail,b))
        for j in (0,len(section)-1):
            radius,height=section[j]
            if not radius: continue
            center=len(vertices); vertices.append(V(0,height,0)); uv.append((.5,.5))
            start=len(vertices)
            for k in range(detail):
                p=vertices[j*detail+k]; vertices.append(p); uv.append((.5+.5*p.x()/radius,.5+.5*p.z()/radius))
            for k in range(detail):
                a=start+k; b=start+(k+1)%detail
                faces.extend((center,a,b) if j==0 else (center,b,a))
    else:
        ring = section
        previous=None; n=len(ring)
        for j,origin in enumerate(path):
            tangent=(path[min(len(path)-1,j+1)]-path[max(0,j-1)]).normalized()
            if tangent.isNull(): raise ValueError('The path reverses direction at a coincident sample.')
            if previous is None:
                guide=V(1,0,0) if abs(tangent.x())<.9 else V(0,0,1)
                u=(guide-tangent*V.dotProduct(guide,tangent)).normalized()
            else:
                u=QQuaternion.rotationTo(previous,tangent).rotatedVector(u).normalized()
            v=V.crossProduct(tangent,u).normalized(); previous=tangent
            for i,(x,y) in enumerate(ring):
                vertices.append(origin+x*u+y*v); uv.append((i/n,j/(len(path)-1)))
                if j:
                    a=(j-1)*n+i; b=(j-1)*n+(i+1)%n
                    faces.extend((a,b,b+n,a,b+n,a+n))
        for j in (0,len(path)-1):
            start=len(vertices)
            vertices.extend(vertices[j*n:j*n+n]); uv.extend(ring)
            for a,b,c in zip(cap[::3],cap[1::3],cap[2::3]):
                faces.extend((start+a,start+b,start+c) if j else (start+a,start+c,start+b))
    model=indexed_mesh(mode,vertices,uv,faces)
    model['asset']['extras']={'operation':mode,'profile':profile,'path':control,'detail':detail}
    return model


def profile_file(mode, profile, path, detail):
    """Return the same content-addressed file as Model from Profile, plus local geometry metrics."""
    model = profile_mesh(mode, profile, path, detail)
    relative, content = _mesh_file('procedural', mode.lower(), model)
    primitive = model['meshes'][0]['primitives'][0]
    positions = model['accessors'][primitive['attributes']['POSITION']]
    indices = model['accessors'][primitive['indices']]
    metrics = dict(mesh=relative, vertices=positions['count'], triangles=indices['count'] // 3,
                   bounds=dict(min=positions['min'], max=positions['max']))
    return content, metrics
