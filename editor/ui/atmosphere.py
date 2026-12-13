"""Scene lighting, atmosphere and presentation controls."""
from copy import deepcopy
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,
                               QFormLayout,QSpinBox)
from editor.core.feature_pipeline import ATMOSPHERES


def edit_atmosphere(window):
    if not window.project_path:
        return
    after=deepcopy(window.scene)
    scene=after.setdefault('features',{}).setdefault('3d',{})
    air=scene.get('atmosphere',{})
    post=scene.get('post_process',{})
    reflection=scene.get('reflections',{})
    present=scene.get('presentation',{})
    dialog=QDialog(window)
    dialog.setWindowTitle('Atmosphere and render quality')
    form=QFormLayout(dialog)
    preset=QComboBox()
    preset.addItems(['Use scene sky and lights',*ATMOSPHERES])
    if air: preset.setCurrentText(air.get('preset','Dawn'))
    form.addRow('Sky and sunlight',preset)
    fog=QDoubleSpinBox()
    fog.setRange(0,8)
    fog.setSingleStep(.1)
    fog.setValue(air.get('fog',1))
    form.addRow('Distance fog multiplier',fog)
    cycle=QDoubleSpinBox()
    cycle.setRange(0,86400)
    cycle.setSpecialValueText('Fixed time')
    cycle.setValue(air.get('cycle_seconds',0))
    form.addRow('Day length (s, Dawn through Night)',cycle)
    def checkbox(label,checked):
        field=QCheckBox(label)
        field.setChecked(checked)
        form.addRow(field)
        return field
    key=next((light for light in scene.get('lights',[]) if light.get('kind')=='directional'),None)
    shadows=checkbox('Directional sun shadows',bool(key and key.get('casts_shadow')))
    hdr=checkbox('HDR and tone mapping',post.get('enabled',False))
    aa=checkbox('FXAA (requires HDR)',post.get('fxaa',True))
    taa=checkbox('Temporal AA with FXAA fallback',post.get('taa',False))
    def update_aa():
        taa.setEnabled(hdr.isChecked())
        aa.setEnabled(hdr.isChecked() and not taa.isChecked())
    hdr.toggled.connect(update_aa)
    taa.toggled.connect(update_aa)
    update_aa()
    planar=checkbox('Planar reflections',reflection.get('enabled',True) and reflection.get('planar',True))
    ssr=checkbox('Screen-space reflections',reflection.get('enabled',True) and reflection.get('ssr',True))
    for field in (planar,ssr): field.setEnabled(bool(reflection.get('entity')))
    lod=scene.get('lod',{})
    radius=QDoubleSpinBox()
    radius.setRange(0,10000)
    radius.setValue(lod.get('radius',25))
    radius.setEnabled(bool(lod.get('models')))
    form.addRow('High-detail model radius (world units)',radius)
    in_game=checkbox('Tab opens settings during play',present.get('play_settings',False))
    fps=QSpinBox()
    fps.setRange(1,240)
    fps.setValue(present.get('fps',60))
    form.addRow('Standalone game FPS limit',fps)
    vsync=checkbox('Standalone game VSync',present.get('vsync',True))
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if not dialog.exec(): return
    if preset.currentIndex():
        scene['atmosphere']={**air,'preset':preset.currentText(),'fog':fog.value(),
                             'cycle_seconds':max(1,cycle.value()) if cycle.value() else 0}
    else:
        scene.pop('atmosphere',None)
    if key is None and shadows.isChecked():
        key=dict(kind='directional',direction=[.345,.225,-1],color=[1,.86,.65],intensity=2.9)
        scene.setdefault('lights',[]).insert(0,key)
    if key is not None: key['casts_shadow']=shadows.isChecked()
    scene['post_process']={**post,'enabled':hdr.isChecked(),'fxaa':aa.isChecked(),'taa':taa.isChecked()}
    if reflection.get('entity'):
        reflection.update(planar=planar.isChecked(),ssr=ssr.isChecked(),
                          enabled=planar.isChecked() or ssr.isChecked())
    if lod: lod['radius']=radius.value()
    scene['presentation']=dict(present,fps=fps.value(),vsync=vsync.isChecked(),play_settings=in_game.isChecked())
    window.push_scene('Set atmosphere and render quality',after,window.selected_entity_id())
