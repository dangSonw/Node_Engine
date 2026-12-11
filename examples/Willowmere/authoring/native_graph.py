"""Build the editable graph with the stock NodeEngine registry."""
from editor.core.builder import GraphBuilder


def make_graph():
    from editor.core.exploration import controller
    walk=controller(toggle_look=True)
    b = GraphBuilder('Lakeshore walk', functions=[walk])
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

    camera='camera'
    node('start','On Game Start',(0,0))
    node('activate','Set Active Camera',(1,0),In=out('start'),Camera=camera)
    node('blossom','Spawn Entity',(2,0),In=out('activate'),Name='Spawned water lily',Mesh='assets/models/lily-blossom.glb')
    node('attach','Set Parent',(3,0),In=out('blossom'),Child=out('blossom','Entity'),Parent='lily_marker')
    pos=node('start_pos','Get Position',(2,2),Entity=camera)
    altitude=node('start_y','Vector Y',(3,2),Vector=pos)
    above=node('above_camera','Vector Add',(3,3),A=pos,B=[0,64,0])
    node('ground_start','Physics Raycast',(4,0),In=out('attach'),Origin=above,Displacement=[0,-160,0],Mask=1)
    ground=node('floor_y','Vector Y',(5,2),Vector=out('ground_start','Point'))
    offset=node('offset','Subtract',(6,2),A=altitude,B=ground)
    node('found_ground','Branch',(5,0),In=out('ground_start'),Condition=out('ground_start','Hit'))
    node('remember_height','Set Variable',(7,0),In=out('found_ground','True'),Name='eye_height',Value=offset)

    node('update','On Update',(0,6))
    height=node('height','Get Variable',(0,8),Name='eye_height')
    latch=node('look_latch','Get Variable',(0,9),Name='look_lock')
    locked=node('look_active','Greater',(1,9),A=latch,B=.5)
    node('explore',walk['name'],(1,6),In=out('update'),Camera=camera,EyeHeight=height,MinGround=.024,FreeLook=locked)
    node('next_sky','On Key Pressed',(0,11),Filter='T')
    step=node('sky_step','Get Variable',(0,13),Name='sky_step')
    inc=node('advance_sky','Add',(1,13),A=step,B=1.)
    value=node('wrap_sky','Modulo',(2,13),A=inc,B=7.)
    node('apply_sky','Set Variable',(3,11),In=out('next_sky'),Name='sky_step',Value=value)
    node('gust','On Key Pressed',(0,16),Filter='G')
    clock=node('gust_clock','Get Game Time',(0,17))
    node('start_gust','Set Variable',(1,16),In=out('gust'),Name='gust_time',Value=clock)
    node('right_click','On Mouse Button',(0,20),Filter='MouseRight')
    left=node('left_shift','Is Key Held',(0,22),Key='Left Shift')
    right=node('right_shift','Is Key Held',(0,23),Key='Right Shift')
    shift=node('shift','OR',(1,22),A=left,B=right)
    pressed=node('shift_press','AND',(2,22),A=shift,B=out('right_click','Down'))
    node('chord','Branch',(2,20),In=out('right_click'),Condition=pressed)
    previous=node('previous_latch','Get Variable',(2,22),Name='look_lock')
    flipped=node('flip_lock','Subtract',(3,22),A=1.,B=previous)
    node('store_lock','Set Variable',(4,20),In=out('chord','True'),Name='look_lock',Value=flipped)
    current=node('stored_lock','Get Variable',(4,22),Name='look_lock')
    request=node('want_lock','Greater',(5,22),A=current,B=.5)
    node('capture_pointer','Lock Cursor',(6,20),In=out('store_lock'),Locked=request)
    return b.graph
