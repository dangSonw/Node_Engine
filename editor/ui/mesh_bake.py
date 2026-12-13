from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QLabel, QPushButton
from editor.core.mesh_bake import bake_boolean, box_proxy, read_geometry, simplified_asset
from editor.core.scene import entity, set_entity_property
from .procedural_mesh import MeshDialog


class SolidToolsDialog(MeshDialog):
    def __init__(self, root, scene, eid, boolean, parent):
        super().__init__(root, 'Boolean solids' if boolean else 'LOD and collision proxy', parent)
        self.scene, self.eid, self.boolean = scene, eid, boolean
        self.task = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.finish_task)
        source = entity(scene, eid)
        self.form.addRow('Source', QLabel(source['name']))
        if not boolean:
            self.edit_mesh = QPushButton('Edit vertices, edges and faces…')
            self.edit_mesh.clicked.connect(self.edit_geometry)
            self.form.addRow(self.edit_mesh)
        self.operation = QComboBox()
        self.form.addRow('Operation', self.operation)
        if boolean:
            self.operation.addItems(['Union', 'Subtract', 'Intersect'])
            self.other = QComboBox()
            for item in scene['entities']:
                if item.get('mesh') and item['id'] != eid:
                    self.other.addItem(item['name'], item['id'])
            self.form.addRow('Second operand', self.other)
            self.hide_inputs = QCheckBox('Hide input meshes after baking')
            self.hide_inputs.setChecked(True)
            self.form.addRow(self.hide_inputs)
            hint = 'Bakes static triangle geometry into a new entity using the source entity material.'
        else:
            self.operation.addItems(['Bake reduced mesh', 'Fit box collider'])
            self.percent = self.number('Target triangles (%)', 1, 99, 50)
            self.operation.currentIndexChanged.connect(lambda index: self.percent.setEnabled(index == 0))
            hint = ('Reduced meshes use the entity material. Baking replaces the selected mesh binding. '
                    'Imported UVs, textures and vertex colors stay in the source asset. '
                    'Fit box collider replaces the collider on this entity.')
        label = QLabel(hint)
        label.setWordWrap(True)
        self.form.addRow(label)
        self.buttons = self.findChild(QDialogButtonBox)
        if boolean and not self.other.count():
            self.error.setText('Create a second mesh entity first.')
            self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)

    def edit_geometry(self):
        from editor.core.mesh_direct import open_mesh
        from .mesh_direct import DirectMeshDialog
        try:
            mesh = open_mesh(self.root, entity(self.scene, self.eid).get('mesh', ''))
            dialog = DirectMeshDialog(self.root, mesh, self)
            try:
                if dialog.exec() != QDialog.Accepted:
                    return
                self.after = set_entity_property(self.scene, self.eid, 'mesh', dialog.relative)
                self.selection = self.eid
                self.description = 'Edit mesh geometry'
                self.accept()
            finally:
                dialog.deleteLater()
        except (OSError, ValueError, RecursionError) as error:
            self.error.setText(str(error))

    def reject(self):
        if self.task is None:
            super().reject()

    def bake(self):
        if self.task:
            return
        operation = self.operation.currentText()
        eid, root, scene = self.eid, self.root, self.scene
        other = self.other.currentData() if self.boolean else None
        hide = self.boolean and self.hide_inputs.isChecked()
        percent = None if self.boolean else self.percent.value()

        def process():
            if other:
                after, result = bake_boolean(root, scene, eid, other, operation, hide)
                return after, result, operation + ' baked'
            item = entity(scene, eid)
            geometry = read_geometry(root, item)
            triangles = len(geometry.faces)
            if operation == 'Fit box collider':
                proxy = box_proxy(geometry, item.get('rigid_body'))
                after = set_entity_property(scene, eid, 'rigid_body', proxy)
                from editor.core.landscape import mesh_signature
                entity(after,eid)['collider_source']=mesh_signature(root,item['mesh'])
                return after, eid, f'Fit one box to {triangles:,} triangles'
            asset, reduced = simplified_asset(root, geometry, percent)
            after = set_entity_property(scene, eid, 'mesh', asset)
            return after, eid, f'LOD baked · {triangles:,} → {reduced:,} triangles'

        self.buttons.setEnabled(False)
        if not self.boolean:
            self.edit_mesh.setEnabled(False)
        self.operation.setEnabled(False)
        self.error.setText('Processing geometry…')
        worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mesh-bake')
        self.task = worker.submit(process)
        worker.shutdown(wait=False)
        self.timer.start(30)

    def finish_task(self):
        if not self.task.done():
            return
        task, self.task = self.task, None
        self.timer.stop()
        try:
            self.after, self.selection, self.description = task.result()
        except Exception as error:
            self.buttons.setEnabled(True)
            if not self.boolean:
                self.edit_mesh.setEnabled(True)
            self.operation.setEnabled(True)
            self.error.setText(str(error))
            return
        self.accept()
