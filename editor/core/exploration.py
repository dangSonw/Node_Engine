"""Editable first-person camera controller assembled from stock gameplay nodes."""
from .builder import GraphBuilder
from .functions import ENTRY, RETURN

BOUNDS = dict(min_x=-19., max_x=19., min_z=-26., max_z=13.)
AXES = {name: dict(negative=[neg], positive=[pos]) for name, neg, pos in
        [('strafe','A','D'), ('walk','W','S'), ('yaw','Right','Left'), ('pitch','Down','Up')]}


def controller(fid=1137100, *, toggle_look=False):
    inputs=[dict(name='Camera',type='entity',default='camera'),
            dict(name='Speed',type='float',default=3.5),dict(name='EyeHeight',type='float',default=1.58),
            dict(name='MinGround',type='float',default=-10000.)]
    if toggle_look:
        inputs.append(dict(name='FreeLook',type='bool',default=False))
    definition=dict(id=fid,name='Explore on foot',pure=False,inputs=inputs,outputs=[])
    b=GraphBuilder('Explore on foot')
    def node(key, kind, xy, **inputs):
        literal = {k: v for k, v in inputs.items() if not isinstance(v, tuple)}
        b.add(key, kind, **literal)
        b.graph['nodes'][-1]['position'] = [xy[0]*265, xy[1]*160]
        for port, wire in inputs.items():
            if isinstance(wire, tuple):
                b.connect(*wire, key, port)
        return (key, 'Value')

    def out(key, port='Out'):
        return (key, port)

    camera=out('entry','Camera')
    b.graph['nodes'].append(dict(id='entry',type=ENTRY,position=[0,0],values={}))
    dt=node('dt','Get Delta Time',(0,9))
    mouse=node('mouse','Get Mouse Delta',(0,11))
    held=node('looking','Is Key Held',(0,13),Key='MouseRight')
    if toggle_look:
        held=node('look_enabled','OR',(1,14),A=held,B=out('entry','FreeLook'))
    rot=node('orientation','Get Rotation',(0,15),Entity=camera)
    parts={}
    for a,component,sign,row in [('yaw','X',-1,7),('pitch','Y',-1,12)]:
        turn=node(a+'_axis','Get Input Axis',(1,row),Axis=a)
        rate=node(a+'_rate','Multiply',(2,row),A=turn,B=80.)
        delta=node(a+'_dt','Multiply',(3,row),A=rate,B=dt)
        mouse_axis=node(a+'_mouse','Vector '+component,(1,row+1),Vector=mouse)
        sensitivity=node(a+'_gain','Multiply',(2,row+1),A=mouse_axis,B=.13*sign)
        drag=node(a+'_drag','Select Float',(3,row+1),Condition=held,**{'True':sensitivity,'False':0.})
        change=node(a+'_change','Add',(4,row),A=delta,B=drag)
        initial=node(a+'_initial','Vector '+('Y' if a=='yaw' else 'X'),(4,row+1),Vector=rot)
        parts[a]=node(a+'_result','Add',(5,row),A=initial,B=change)
    pitch=node('pitch_limit','Clamp',(6,12),Value=parts['pitch'],Min=-80.,Max=80.)
    roll=node('roll','Vector Z',(5,14),Vector=rot)
    angles=node('new_angles','Make Vector3',(7,9),X=pitch,Y=parts['yaw'],Z=roll)
    node('turn','Set Rotation',(8,6),In=out('entry'),Entity=camera,Value=angles)

    x=node('strafe','Get Input Axis',(0,20),Axis='strafe')
    z=node('walk','Get Input Axis',(0,21),Axis='walk')
    intent=node('wish','Make Vector3',(1,20),X=x,Z=z)
    mag=node('speed_check','Magnitude',(2,19),Vector=intent)
    moving=node('walking','Greater',(3,19),A=mag,B=.001)
    node('if_walk','Branch',(9,6),In=out('turn'),Condition=moving)
    flat=node('normalise','Normalize',(2,21),Vector=intent)
    yaw=node('heading','Vector Y',(1,23),Vector=rot)
    yaw_vector=node('yaw_only','Make Vector3',(2,23),Y=yaw)
    direction=node('world_dir','Rotate Vector',(3,21),Vector=flat,Rotation=yaw_vector)
    speed=node('stride','Multiply',(3,23),A=dt,B=out('entry','Speed'))
    step=node('world_step','Vector Scale',(4,21),Vector=direction,Scale=speed)
    current=node('current','Get Position',(4,23),Entity=camera)
    feet=node('feet','Vector Subtract',(5,28),A=current,B=out('eye_vector','Value'))
    node('eye_vector','Make Vector3',(4,29),Y=out('entry','EyeHeight'))
    raised=node('shin','Vector Add',(6,28),A=feet,B=[0,.32,0])
    node('obstacle','Physics Sphere Cast',(7,29),In=out('if_walk','True'),Origin=raised,Radius=.25,Displacement=step,Mask=2)
    # A miss returns a zero normal, so projecting onto it leaves the stride intact.
    normal=out('obstacle','Normal')
    wall_x=node('wall_x','Vector X',(8,29),Vector=normal)
    wall_z=node('wall_z','Vector Z',(8,31),Vector=normal)
    wall=node('wall','Make Vector3',(9,29),X=wall_x,Z=wall_z)
    inward=node('inward','Project Vector',(10,29),Vector=step,On=wall)
    slide=node('slide','Vector Subtract',(11,29),A=step,B=inward)
    dest=node('candidate','Vector Add',(5,21),A=current,B=slide)
    nx=node('nx','Vector X',(6,20),Vector=dest)
    nz=node('nz','Vector Z',(6,22),Vector=dest)
    limits={axis:node('limit_'+axis,'Get Variable',(5,25+i),Name='walk_'+axis)
            for i,axis in enumerate(BOUNDS)}
    bx=node('bound_x','Clamp',(7,20),Value=nx,Min=limits['min_x'],Max=limits['max_x'])
    bz=node('bound_z','Clamp',(7,22),Value=nz,Min=limits['min_z'],Max=limits['max_z'])
    origin=node('cast_origin','Make Vector3',(8,20),X=bx,Y=64.,Z=bz)
    # Sweep the actual bounded path as a second wall can block the tangent.
    height=node('current_y','Vector Y',(7,24),Vector=current)
    bounded=node('bounded','Make Vector3',(8,24),X=bx,Y=height,Z=bz)
    travel=node('travel','Vector Subtract',(9,24),A=bounded,B=current)
    node('clearance','Physics Sphere Cast',(10,24),In=out('obstacle'),Origin=raised,Radius=.25,Displacement=travel,Mask=2)
    node('blocked','Branch',(11,24),In=out('clearance'),Condition=out('clearance','Hit'))
    node('sample_ground','Physics Raycast',(10,18),In=out('blocked','False'),Origin=origin,Displacement=[0,-140,0],Mask=1)
    y=node('terrain_y','Vector Y',(11,21),Vector=out('sample_ground','Point'))
    dry=node('bank','Greater',(12,21),A=y,B=out('entry','MinGround'))
    ok=node('walkable','AND',(13,20),A=dry,B=out('sample_ground','Hit'))
    node('allow','Branch',(14,18),In=out('sample_ground'),Condition=ok)
    eye=out('entry','EyeHeight')
    new_y=node('surface_eye','Add',(13,23),A=y,B=eye)
    move=node('destination','Make Vector3',(14,22),X=bx,Y=new_y,Z=bz)
    node('move','Set Position',(15,18),In=out('allow','True'),Entity=camera,Value=move)

    for i,(source,port) in enumerate([('if_walk','False'),('blocked','True'),('allow','False'),('move','Out')]):
        end='return_'+str(i)
        b.graph['nodes'].append(dict(id=end,type=RETURN,position=[4400,i*260+2900],values={}))
        b.connect(source,port,end,'In')
    return dict(definition,graph=b.graph)
