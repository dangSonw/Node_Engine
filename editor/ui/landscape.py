"""Editor actions for native scenes and the exploration controller."""
from copy import deepcopy
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QTemporaryDir
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                              QFormLayout, QLabel, QLineEdit, QPushButton, QSpinBox)
from editor.core import scene as scenes
from editor.core.exploration import AXES, BOUNDS, controller
from editor.core.input import empty_input
from editor.core.landscape import batch_colliders, mesh_signature, paint, terrain_edges
from .functions import FunctionsCommand


class LandscapeTools:
    def __init__(self, window, menu):
        self.window = window
        self.mode = None
        self.first = None
        self.brush = {}
        self.camera_image = None
        self.preview_dir = QTemporaryDir()
        self.isolation = ()
        self.edges_key = self.edges = None
        from .atmosphere import edit_atmosphere
        menu.addAction('Atmosphere and render quality…',lambda: edit_atmosphere(window))
        menu = menu.addMenu('Landscape tools')
        self.isolate = menu.addAction('Isolate selected entities')
        self.isolate.setCheckable(True)
        self.isolate.toggled.connect(self.toggle_isolation)
        self.wire = menu.addAction('Show selected terrain collider')
        self.wire.setCheckable(True)
        self.wire.toggled.connect(window.transform_tools.sync)
        menu.addAction('Fit obstacle colliders to selection', self.colliders)
        menu.addAction('Install exploration controller', self.install)
        menu.addAction('Draw walk area (two corners)', lambda: self.arm('area'))
        menu.addAction('Vegetation wind…', self.wind_dialog)
        menu.addAction('Vegetation brush…', self.brush_dialog)
        menu.addAction('Detach painted instance', self.detach)

    def notice(self, message):
        self.window.statusBar().showMessage(str(message), 7000)

    def toggle_isolation(self, enabled):
        w = self.window
        ids = w.selected_entity_ids() if enabled else []
        if enabled and (not ids or not w.editing_scene):
            self.isolate.setChecked(False)
            self.notice('Select one or more entities in Scene view.')
            return
        selected = set(ids)
        for eid in ids:
            selected.update(scenes.descendant_ids(w.scene,eid))
        self.isolation = tuple(sorted(selected))
        if w.editing_scene and w.runtime.ready:
            w.runtime.send('isolate_selection', entities=self.isolation)
            if len(ids)==1:
                w.runtime.send('focus_entity',entity=ids[0])
            w.transform_tools.sync()

    def aspect(self):
        from editor.core.game_window import game_window
        settings=game_window(self.window.project)
        return settings['width']/settings['height']

    def overlays(self):
        w = self.window
        cameras = [e['id'] for e in w.scene.get('entities',[]) if e.get('camera')
                   and (not self.isolation or e['id'] in self.isolation)]
        eid = w.selected_entity_id()
        config = dict(cameras=cameras,camera_aspect=self.aspect())
        if self.wire.isChecked() and eid:
            key = (id(w.scene), eid)
            if key != self.edges_key:
                self.edges = terrain_edges(scenes.entity(w.scene,eid).get('rigid_body'))
                self.edges_key = key
            config.update(lines=self.edges, wire_entity=eid)
        if self.mode == 'area' and self.first:
            x,y,z = self.first
            config.update(lines=[[[x-.35,y,z],[x+.35,y,z]],[[x,y,z-.35],[x,y,z+.35]]],wire_entity='')
        elif self.mode == 'area' or self.show_bounds:
            values=w.scene['variables']
            if all('walk_'+k in values for k in BOUNDS):
                a,b,c,d=(values['walk_'+k] for k in BOUNDS)
                y=w.scene.get('walk_area_y',.05)
                pts=[[a,y,c],[b,y,c],[b,y,d],[a,y,d]]
                if not config.get('lines'):
                    config.update(lines=[[pts[i],pts[(i+1)%4]] for i in range(4)],wire_entity='')
        return config

    show_bounds = False

    def colliders(self):
        w=self.window
        ids=w.selected_entity_ids()
        if not ids or not w.project_path:
            self.notice('Select one or more mesh instances.')
            return
        try:
            after=batch_colliders(w.project_path.parent,w.scene,ids)
            w.push_scene('Fit obstacle colliders',after,ids)
        except (ValueError,OSError) as error:
            self.notice(error)

    def install(self):
        w=self.window
        if not w.project_path: return
        existing=next((f for f in w.adapter.functions if f['name']=='Explore on foot'),None)
        if existing:
            w.edit_function(existing['id'])
            return
        fid=1137100
        while any(f['id']==fid for f in w.adapter.functions): fid+=1
        definition=controller(fid)
        after=deepcopy(w.scene)
        if not after.get('active_camera'):
            from editor.core.camera import create_camera
            after,_=create_camera(after)
        for key,value in BOUNDS.items():
            after['variables'].setdefault('walk_'+key,value)
        inputs=after.setdefault('input',empty_input())
        for key,value in AXES.items():
            inputs['axes'].setdefault(key,deepcopy(value))
        try: scenes.validate_scene(after)
        except ValueError as error:
            self.notice(error)
            return
        stack=w.adapter.graph.undo_stack()
        stack.beginMacro('Install exploration controller')
        try:
            w.push_scene('Walk area and input axes',after,w.selected_entity_id())
            stack.push(FunctionsCommand(w,[*w.adapter.functions,definition]))
            call=w.adapter.add(fid)
            cam=after.get('active_camera')
            if cam: call.set_property('value_Camera',cam)
            reg=w.adapter.registry
            tick=next((n for n in w.adapter.graph.all_nodes() if w.adapter.spec_for(n).name=='On Update'),None)
            if tick is None: tick=w.adapter.add(reg.by_name('On Update').id,[-320,0])
            output=tick.outputs()['Out']
            targets=output.connected_ports()
            if targets:
                seq=w.adapter.add(reg.by_name('Sequence').id)
                output.disconnect_from(targets[0])
                output.connect_to(seq.inputs()['In'])
                seq.outputs()['First'].connect_to(targets[0])
                output=seq.outputs()['Then']
            output.connect_to(call.inputs()['In'])
        finally:
            stack.endMacro()
        self.notice('Explore on foot uses the game camera, ground mask 1 and obstacle mask 2.')

    def arm(self,mode):
        w=self.window
        if not w.editing_scene or not w.runtime.ready:
            self.notice('Open the native Scene view first.')
            return
        self.first=None
        self.mode=mode
        w.transform_tools.tool.setCurrentText('Select')
        w.transform_tools.sync()
        self.notice('Click two opposite ground corners.' if mode=='area' else 'Click terrain to stamp plants. Esc ends painting.')
        w.focus_game_view()

    def wind_dialog(self):
        w=self.window
        if not w.project_path: return
        after=deepcopy(w.scene)
        settings=after.setdefault('features',{}).setdefault('3d',{})
        wind=settings.get('wind',{})
        dlg=QDialog(w)
        dlg.setWindowTitle('Vegetation wind')
        form=QFormLayout(dlg)
        tag=QLineEdit(wind.get('tag','wind'))
        form.addRow('Entity tag',tag)
        strength=QDoubleSpinBox()
        strength.setDecimals(3)
        strength.setRange(0,2)
        strength.setValue(wind.get('strength',.08))
        form.addRow('Tip displacement per unit height',strength)
        speed=QDoubleSpinBox()
        speed.setRange(0,100)
        speed.setValue(wind.get('speed',2.4))
        form.addRow('Speed (radians per second)',speed)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec():
            settings['wind']=dict(wind,tag=tag.text().strip(),strength=strength.value(),speed=speed.value())
            try: w.push_scene('Set vegetation wind',scenes.validate_scene(after),w.selected_entity_id())
            except ValueError as error: self.notice(error)
        dlg.deleteLater()

    def brush_dialog(self):
        w=self.window
        if not w.project_path: return
        dlg=QDialog(w)
        dlg.setWindowTitle('Vegetation brush')
        form=QFormLayout(dlg)
        models=QComboBox()
        for path in sorted((w.project_path.parent/'assets').rglob('*')):
            if path.suffix.lower() in ('.glb','.gltf'):
                models.addItem(path.relative_to(w.project_path.parent).as_posix())
        form.addRow('Plant model',models)
        fields={}
        for key,label,start,low,high in [('radius','Brush radius',2,.01,100),('density','Plants per square unit',1,.01,100),
                ('slope','Maximum slope (degrees)',45,0,90),('low','Minimum elevation',-10000,-1e6,1e6),
                ('high','Maximum elevation',10000,-1e6,1e6),('seed','Random seed',42,0,2147483647)]:
            field=QSpinBox() if key=='seed' else QDoubleSpinBox()
            field.setRange(low,high)
            field.setValue(self.brush.get(key,start))
            form.addRow(label,field)
            fields[key]=field
        models.setCurrentText(self.brush.get('model',''))
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() and models.currentText():
            self.brush={k:v.value() for k,v in fields.items()}
            self.brush['model']=models.currentText()
            self.arm('brush')
        dlg.deleteLater()

    def detach(self):
        w=self.window
        eid=w.selected_entity_id()
        if not eid: return
        item=scenes.entity(w.scene,eid)
        group=item.get('parent')
        if not group or 'brush_seed' not in scenes.entity(w.scene,group):
            self.notice('Select an individual plant from a vegetation stamp.')
            return
        from editor.core.mesh_bake import world_transform
        import trimesh
        import numpy as np
        world=world_transform(w.scene,item)
        scale,shear,angles,position,_=trimesh.transformations.decompose_matrix(world)
        if np.max(np.abs(shear))>1e-6:
            self.notice('This parent transform introduces shear. Restore uniform parent scale before detaching.')
            return
        matrix=trimesh.transformations.euler_matrix(*angles)
        y,x,z=trimesh.transformations.euler_from_matrix(matrix,'ryxz')
        after=deepcopy(w.scene)
        target=scenes.entity(after,eid)
        target.pop('parent')
        target.update(position=position.tolist(),rotation=np.degrees([x,y,z]).tolist(),scale=scale.tolist())
        w.push_scene('Detach plant',scenes.validate_scene(after),eid)

    def handle(self,m):
        w=self.window
        event=m.get('event')
        if event=='release_focus':
            self.mode=None
            self.first=None
            w.transform_tools.sync()
        if event=='camera_thumbnail':
            if self.camera_image and self.camera_image[0]==m['entity']:
                from shiboken6 import isValid
                label=self.camera_image[1]
                if isValid(label):
                    pix=QPixmap.fromImage(QImage(m['path']))
                    label.setPixmap(pix.scaled(260,155,Qt.KeepAspectRatio,Qt.SmoothTransformation))
            return True
        if event in ('camera_fov','camera_aligned') and w.editing_scene:
            eid=m['entity']
            after=deepcopy(w.scene)
            item=scenes.entity(after,eid)
            if event=='camera_fov': item['camera']['fov']=m['fov']
            else: item.update(position=m['position'],rotation=m['rotation'])
            w.push_scene('Adjust scene camera',scenes.validate_scene(after),eid)
            return True
        if event!='entity_picked' or not self.mode or not w.editing_scene: return False
        if 'point' not in m:
            self.notice('Click a rendered terrain surface.')
            return True
        point=m['point']
        if self.mode=='brush':
            try:
                after,eid=paint(w.project_path.parent,w.scene,m['entity'],center=point,**self.brush)
                w.push_scene('Paint vegetation',after,eid)
            except (ValueError,OSError) as error: self.notice(error)
        elif self.first is None:
            self.first=point
            w.transform_tools.sync()
            self.notice('Click the opposite corner of the walk area.')
        else:
            a,_,c=self.first
            b,y,d=point
            if abs(a-b)<.01 or abs(c-d)<.01:
                self.notice('Choose a corner with a different X and Z.')
                return True
            after=deepcopy(w.scene)
            after['variables'].update(walk_min_x=min(a,b),walk_max_x=max(a,b),walk_min_z=min(c,d),walk_max_z=max(c,d))
            after['walk_area_y']=y+.05
            self.mode=None
            self.first=None
            self.show_bounds=True
            w.push_scene('Draw walk area',after,w.selected_entity_id())
        return True

    def inspector(self,item):
        w=self.window
        if item.get('collider_source') and item.get('mesh'):
            try: stale=mesh_signature(w.project_path.parent,item['mesh'])!=item['collider_source']
            except (OSError,ValueError): stale=True
            if stale: w.inspector_form.addRow(QLabel('Source mesh changed. Review or rebuild the collider.'))
        if item.get('mesh') and w.project_path:
            orbit=QPushButton('Orbit model in Inspector')
            w.inspector_form.addRow(orbit)
            def open_orbit():
                from .asset_browser import model_widget
                try:
                    viewer=model_widget(w.project_path.parent,item['mesh'],w.inspector)
                    w.inspector_form.insertRow(1,viewer)
                    orbit.hide()
                except (ValueError,OSError) as error: self.notice(error)
            orbit.clicked.connect(open_orbit)
        if item.get('camera') and w.editing_scene and w.runtime.ready:
            eid=item['id']
            image=QLabel('Camera preview')
            self.camera_image=eid,image
            w.inspector_form.addRow(image)
            target=str(Path(self.preview_dir.path())/'camera-preview.bmp')
            QTimer.singleShot(100,image,lambda:w.runtime.ready and w.editing_scene and
                              w.runtime.send('camera_thumbnail',entity=eid,path=target,aspect=self.aspect()))
            align=QPushButton('Align camera to editor view')
            align.clicked.connect(lambda:w.runtime.send('align_camera',entity=eid))
            w.inspector_form.addRow(align)
