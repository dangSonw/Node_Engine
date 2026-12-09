from PySide6.QtWidgets import QDialog,QDoubleSpinBox,QFormLayout,QHBoxLayout,QLabel,QPushButton


class SurfaceRayDialog(QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.window=window
        self.setWindowTitle('Trace Surface Ray')
        form=QFormLayout(self)
        self.coordinates=[]
        for label,values in [('Ray origin',(0,5,0)),('Direction',(0,-1,0))]:
            row=QHBoxLayout()
            fields=[]
            for value in values:
                f=QDoubleSpinBox()
                f.setDecimals(4)
                f.setRange(-100000,100000)
                f.setValue(value)
                fields.append(f)
                row.addWidget(f)
            form.addRow(label,row)
            self.coordinates.append(fields)
        self.button=QPushButton('Trace ray')
        self.result=QLabel()
        self.result.setWordWrap(True)
        form.addRow(self.button)
        form.addRow(self.result)
        self.request=None
        self.button.clicked.connect(self.trace)
        window.runtime.message.connect(self.receive)

    def trace(self):
        origin,direction=([f.value() for f in fields] for fields in self.coordinates)
        if not any(direction):
            self.result.setText('Enter a nonzero ray direction.')
            return
        if not self.window.runtime.ready or not self.window.editing_scene:
            self.result.setText('Open Scene view before tracing a ray.')
            return
        self.request=self.window.runtime.send('trace_surface_ray',origin=origin,direction=direction)
        self.result.setText('Tracing…')

    def receive(self,m):
        if m.get('event')!='surface_ray' or m.get('request')!=self.request:return
        title=(f"Hit {m['entity']} at "+', '.join(f'{v:.3f}' for v in m['point']) if m['entity'] else 'No intersection')
        self.result.setText(f"{title}\n{m['backend']} · {m['detail']}\nBLAS builds {m['blas_builds']} · TLAS builds {m['tlas_builds']} · updates {m['tlas_updates']}")
