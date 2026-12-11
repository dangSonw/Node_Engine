"""Exercise the editor device panel against an installed LifePlan on a dedicated AVD."""
import argparse
import json
import re
import subprocess
from pathlib import Path
from time import monotonic
from xml.etree import ElementTree as ET

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from editor.app_build import binary, sdk_home
from editor.ui.android_device import AndroidDevice


def main(serial, out):
    if not re.fullmatch(r'emulator-[0-9]+',serial):
        raise ValueError('A dedicated test emulator is required')
    adb = binary(sdk_home()/'platform-tools','adb')
    def device(*args):
        return subprocess.check_output([adb,'-s',serial,*args],encoding='utf8',timeout=30).strip()
    assert '1' in (device('shell','getprop','ro.kernel.qemu'),device('shell','getprop','ro.boot.qemu'))
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    panel = AndroidDevice(owner)
    def wait(test):
        end = monotonic()+20
        while monotonic()<end:
            app.processEvents()
            if test():
                return
            QTest.qWait(30)
        raise AssertionError(panel.status.text())
    def bounds(label):
        for _ in range(3):
            device('shell','uiautomator','dump','/data/local/tmp/ne-panel.xml')
            root=ET.fromstring(device('shell','cat','/data/local/tmp/ne-panel.xml'))
            for item in root.iter('node'):
                if label in (item.get('text'),item.get('content-desc')):
                    return list(map(int,re.findall(r'\d+',item.get('bounds'))))
        raise AssertionError(label)
    rotation = device('shell','wm','user-rotation').split()
    try:
        device('shell','am','start','-W','-n','vn.lifeplan.calendar/.LifePlanActivity')
        panel.show()
        wait(lambda:panel.devices.findText(serial)>=0 and not panel.jobs)
        panel.devices.setCurrentText(serial)
        assert not panel.timer.isActive() and panel.screen.frame.isNull()
        panel.capture()
        wait(lambda:not panel.screen.frame.isNull())
        x,y,r,b = bounds('Thêm hoạt động cho ngày đã chọn')
        frame=panel.screen.frame.size()
        scale=panel.screen.pixmap().size()
        point=QPoint(round((x+r)*scale.width()/(2*frame.width())+(panel.screen.width()-scale.width())/2),
                     round((y+b)*scale.height()/(2*frame.height())+(panel.screen.height()-scale.height())/2))
        QTest.mouseClick(panel.screen,Qt.LeftButton,pos=point)
        wait(lambda:'input' not in panel.jobs)
        bounds('Lưu hoạt động')
        panel.input(['keyevent','4'])
        wait(lambda:'input' not in panel.jobs)
        bounds('Thêm hoạt động cho ngày đã chọn')
        device('shell','wm','user-rotation','lock','1')
        panel.live.setChecked(True)
        wait(lambda:panel.screen.frame.width()>panel.screen.frame.height())
        out.parent.mkdir(parents=True,exist_ok=True)
        assert panel.grab().save(str(out.with_suffix('.png')))
        result=dict(serial=serial,avds=[panel.avds.itemText(i) for i in range(panel.avds.count())],
                    portraitTap=True,androidBack=True,landscapeCapture=True)
        panel.close()
        wait(lambda:not panel.jobs)
        assert not panel.timer.isActive()
        result['captureStopsOnClose']=True
        out.write_text(json.dumps(result,indent=2),encoding='utf8')
        print(result)
    finally:
        panel.close()
        if rotation[0]=='free':
            device('shell','wm','user-rotation','free')
        elif rotation[0]=='lock':
            device('shell','wm','user-rotation','lock',rotation[1])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('serial')
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    main(args.serial,args.out)
