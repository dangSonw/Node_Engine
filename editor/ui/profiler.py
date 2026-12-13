"""Process load and submitted scene geometry for the current preview."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import Qt,QPointF,QTimer
from PySide6.QtGui import QColor,QPainter,QPainterPath,QPen
from PySide6.QtWidgets import QWidget,QLabel,QVBoxLayout
from editor.core.process_metrics import ProcessMetrics


class LoadPlot(QWidget):
    def __init__(self):
        super().__init__()
        self.samples=deque(maxlen=90)
        self.setMinimumHeight(70)
        self.setAccessibleName('Runtime CPU and busiest GPU engine history in percent')

    def paintEvent(self,event):
        paint=QPainter(self)
        bounds=self.rect().adjusted(32,7,-7,-7)
        paint.fillRect(self.rect(),QColor('#101820'))
        for value in (0,50,100):
            y=bounds.bottom()-value*bounds.height()/100
            paint.setPen(QColor('#31404d')); paint.drawLine(QPointF(bounds.left(),y),QPointF(bounds.right(),y))
            paint.setPen(QColor('#acbac4')); paint.drawText(1,int(y+4),str(value))
        paint.setRenderHint(QPainter.Antialiasing)
        for key,color in [('cpu','#72dcca'),('gpu','#eeb76a')]:
            path=QPainterPath(); gap=True
            for i,sample in enumerate(self.samples):
                value=sample[key]
                if value is None:
                    gap=True; continue
                point=QPointF(bounds.left()+bounds.width()*i/(self.samples.maxlen-1),
                              bounds.bottom()-max(0,min(100,value))*bounds.height()/100)
                if gap: path.moveTo(point)
                else: path.lineTo(point)
                gap=False
            paint.setPen(QPen(QColor(color),2)); paint.drawPath(path)


class Profiler(QWidget):
    def __init__(self,runtime):
        super().__init__()
        self.runtime=runtime
        self.pid=0
        self.pool=None
        self.sampler=None
        self.future=None
        self.chart=LoadPlot()
        self.reading=QLabel('Start native Preview to collect process samples.')
        self.frame=QLabel()
        layout=QVBoxLayout(self)
        layout.addWidget(self.reading); layout.addWidget(self.chart,1); layout.addWidget(self.frame)
        self.timer=QTimer(self); self.timer.setInterval(1000); self.timer.timeout.connect(self.tick)

    def showEvent(self,event):
        if self.runtime.ready: self.runtime.send('profile_gpu',enabled=True)
        super().showEvent(event); self.tick(); self.timer.start()

    def hideEvent(self,event):
        if self.runtime.ready: self.runtime.send('profile_gpu',enabled=False)
        self.timer.stop(); self.release(); super().hideEvent(event)

    def release(self):
        if self.pool:
            if self.sampler: self.pool.submit(self.sampler.close)
            self.pool.shutdown(wait=False)
        self.pool=self.sampler=self.future=None
        self.pid=0

    def tick(self):
        pid=self.runtime.process.processId() if self.runtime.ready else 0
        if pid!=self.pid:
            self.release()
            self.chart.samples.clear(); self.chart.update()
            if pid:
                self.pid=pid
                self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='preview-profiler')
                self.sampler=ProcessMetrics(pid)
            self.reading.setText('Collecting runtime samples…' if pid else 'Start native Preview to collect process samples.')
        if not self.pool: return
        if self.future:
            if not self.future.done(): return
            sample=self.future.result()
            self.chart.samples.append(sample); self.chart.update()
            def unit(key,suffix):
                return '—' if sample[key] is None else f'{sample[key]:.1f}{suffix}'
            self.reading.setText(f"Runtime PID {pid}     CPU (teal)  {unit('cpu','%')}     GPU (amber)  {unit('gpu','%')}     RAM  {unit('ram',' MiB')}")
        self.future=self.pool.submit(self.sampler.sample)

    def update_frame(self,message):
        samples=message.get('gpu_pass_ms')
        timing=('    GPU  '+'   '.join(f'{name} {value:.3f} ms' for name,value in zip(('Scene','Post / scale','UI / gizmos'),samples))
                if samples else '    GPU pass timing unavailable')
        if message.get('gpu_animation_ms'):
            timing+=f"   Animation {message['gpu_animation_ms']:.3f} ms"
        self.frame.setText(f"Frame {message['frame']}    {message['frame_ms']:.2f} ms    "
                           f"{message.get('scene_draws',0)} mesh draws    {message.get('scene_triangles',0):,} triangles"+timing)
