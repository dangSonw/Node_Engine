"""Keep the embedded SDL surface at the chosen aspect in physical window space."""
from PySide6.QtWidgets import QWidget


class PreviewSurface(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.surface=None
        self.aspect=None
        self.setMinimumSize(160,110)

    def set_surface(self,surface):
        self.surface=surface
        if surface is not None:
            surface.setParent(self)
            self.fit()
            surface.show()

    def set_aspect(self,aspect):
        self.aspect=aspect
        self.fit()

    def fit(self):
        if self.surface is None: return
        w,h=self.width(),self.height()
        if self.aspect:
            w=min(w,round(h*self.aspect))
            h=min(h,round(w/self.aspect))
        self.surface.setGeometry((self.width()-w)//2,(self.height()-h)//2,max(1,w),max(1,h))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit()
