from PySide6.QtWidgets import QComboBox, QInputDialog, QMenu
from editor.core.scene import entity, set_entity_property


class TransformTools:
    def __init__(self, window, bar, menu):
        self.window = window
        self.last = None
        self.step = 1.
        self.tool = QComboBox()
        self.tool.setAccessibleName('Scene transform tool')
        self.tool.setToolTip('Select a scene entity, then drag a colored handle')
        self.tool.addItems(['Select','Move','Rotate','Scale'])
        bar.addWidget(self.tool)
        options = menu.addMenu('Transform handles')
        self.local = options.addAction('Local axes')
        self.local.setCheckable(True)
        self.grid = options.addAction('Show ground grid')
        self.grid.setCheckable(True)
        self.snap = options.addAction('Snap transforms')
        self.snap.setCheckable(True)
        self.snap.setToolTip('Move by grid spacing, rotate by 15°, scale by 0.1')
        options.addAction('Grid spacing…', self.spacing)
        self.tool.currentTextChanged.connect(self.sync)
        for action in (self.local,self.grid,self.snap):
            action.toggled.connect(self.sync)

    def spacing(self):
        value,accepted = QInputDialog.getDouble(self.window,'Ground grid','World units per cell',self.step,.001,10000,3)
        if accepted:
            self.step=value
            self.sync()

    def sync(self,*_):
        window=self.window
        active=bool((window.editing_scene or window.inspect_play) and window.runtime.ready)
        self.tool.setEnabled(active)
        if not active:
            self.last=None
            return
        config=dict(entity=window.selected_entity_id() or '',tool=self.tool.currentText(),
                    local=self.local.isChecked(),grid=self.grid.isChecked(),snap=self.snap.isChecked(),step=self.step)
        if hasattr(window,'landscape') and window.editing_scene:
            config.update(window.landscape.overlays())
        if config!=self.last:
            window.runtime.send('scene_gizmo',**config)
            self.last=config

    def commit(self, message):
        window=self.window
        if not (window.editing_scene or window.inspect_play):
            return
        eid,prop=message['entity'],message['property']
        if prop not in ('position','rotation','scale'):
            return
        try:
            item=entity(window.scene,eid)
        except ValueError:
            return
        try:
            after=set_entity_property(window.scene,eid,prop,message['value'])
            if window.inspect_play:
                window.play_transforms[eid,prop]=message['value']
                window.refresh_actions()
                return
            window.push_scene('Transform '+item['name'],after,eid)
        except ValueError as error:
            window.runtime.send('set_property',entity=eid,property=prop,value=item[prop])
            window.statusBar().showMessage(str(error),5000)
