from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QComboBox, QDialog, QLabel, QVBoxLayout


class FrameDebugger(QDialog):
    def __init__(self, directory, frame, parent):
        super().__init__(parent)
        self.setWindowTitle(f"Frame debugger · frame {frame['frame']}")
        self.resize(760, 560)
        root = Path(directory)
        width, height = frame['scene_width'], frame['scene_height']
        z = np.fromfile(root/'depth.f32',dtype='<f4').reshape(height,width)
        valid = np.isfinite(z) & (z < 1)
        grayscale = np.zeros(z.shape,dtype=np.uint8)
        if valid.any():
            low, high = float(z[valid].min()), float(z[valid].max())
            grayscale[valid] = 255-223*(z[valid]-low)/max(high-low,1e-9)
            depth_info = f'D32 · device depth {low:.6f} – {high:.6f} · nearest surface in white'
        else:
            depth_info = 'D32 · cleared to far plane'
        depth = QImage(grayscale.data,width,height,width,QImage.Format_Grayscale8).copy()
        self.images = [QImage(str(root/'scene.bmp')),depth,QImage(str(root/'output.bmp'))]
        if any(im.isNull() for im in self.images):
            raise ValueError('Incomplete frame capture')
        self.notes = [f"{frame['draws']} mesh draws · {frame['triangles']:,} triangles",depth_info,
                      ' · '.join(filter(None,['Output', 'HDR tonemap' if frame.get('hdr') else '', 'Upscale' if frame['scaled'] else '',
                                             'UI composite' if frame['ui'] else '']))]
        if frame.get('animation_uploaded_poses'):
            self.notes[0] += (
                f"\nAnimation · {frame['animation_uploaded_poses']} updated poses"
                f" · {frame.get('animation_compute_poses', 0)} on GPU"
                f" · {frame.get('animation_dispatches', 0)} dispatches"
                f" · {frame['animation_upload_bytes']:,} B uploaded"
            )
            if frame.get('animation_output_bytes'):
                self.notes[0] += f" · {frame['animation_output_bytes']:,} B compute output"
        layout = QVBoxLayout(self)
        self.stage = QComboBox()
        self.stage.addItems(['Mesh pass · color','Mesh pass · depth','Final output · color'])
        layout.addWidget(self.stage)
        self.image = QLabel()
        self.image.setMinimumSize(160,110)
        self.image.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.image,1)
        self.info = QLabel()
        layout.addWidget(self.info)
        self.stage.currentIndexChanged.connect(self.update_image)
        self.update_image()

    def update_image(self):
        i = self.stage.currentIndex()
        image = self.images[i]
        self.image.setPixmap(QPixmap.fromImage(image).scaled(self.image.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
        self.info.setText(f'{image.width()} × {image.height()}   ·   '+self.notes[i])

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'stage'):
            self.update_image()
