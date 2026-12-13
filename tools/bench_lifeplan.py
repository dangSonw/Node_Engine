"""Windows/Android benchmark for the LifePlan workflow. Run as python -m tools.bench_lifeplan."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
from xml.etree import ElementTree as ET

from editor.core.process_metrics import ProcessMetrics

ROOT = Path(__file__).resolve().parents[1]
PKG = "vn.lifeplan.calendar"


def next_mode(modes, active):
    keys = list(modes)
    if len(keys) < 2 or active not in keys:
        raise ValueError('Calendar modes are missing or the visible view is unknown')
    return keys[(keys.index(active)+1) % len(keys)]


def transitions(attempted, confirmed, expected=None):
    complete = attempted > 0 and attempted == confirmed
    if expected is not None:
        complete = complete and attempted == expected
    return dict(attempted=attempted, confirmed=confirmed, complete=complete)


def exercise_designer(window, stop):
    from PySide6.QtCore import QTimer
    page = window.live_app.page
    attempted = confirmed = 0
    failed = False
    target = None
    deadline = time.monotonic()+8
    inspect = """(() => {
        const buttons = [...document.querySelectorAll('[data-action="mode"]')]
            .filter(el => el.getClientRects().length && !el.disabled);
        const active = buttons.find(el => el.getAttribute('aria-pressed') === 'true')?.dataset.value;
        const grid = {day: '.progressCard', week: '.weekgrid', month: '.monthgrid'}[active];
        const visible = grid && document.querySelector('#workspace '+grid)?.getClientRects().length;
        return JSON.stringify([buttons.map(el => el.dataset.value), visible ? active : null]);
    })()"""

    def check():
        page.runJavaScript(inspect, 0, inspected)

    def inspected(result):
        nonlocal attempted, confirmed, target, deadline, failed
        modes, active = json.loads(result) if result else ([], None)
        if not active or len(modes)<2 or (target and active!=target):
            if time.monotonic()<deadline:
                QTimer.singleShot(40, window, check)
            else:
                failed = True
            return
        if target:
            confirmed += 1
            target = None
            deadline = time.monotonic()+3
            QTimer.singleShot(350, window, check)
            return
        if stop.exists():
            return
        target = next_mode(modes, active)
        attempted += 1
        deadline = time.monotonic()+3
        selector = json.dumps(f'[data-action="mode"][data-value="{target}"]')
        page.runJavaScript(f'document.querySelector({selector}).click()')
        QTimer.singleShot(50, window, check)

    def results():
        stats = transitions(attempted, confirmed)
        if failed:
            stats['complete'] = False
        return stats

    check()
    return results


def android_modes(xml):
    labels = {'Ngày':'day', 'Tuần':'week', 'Tháng':'month'}
    modes = {}
    texts = set()
    for node in ET.fromstring(xml).iter('node'):
        if node.get('package') != PKG:
            continue
        label = node.get('text') or node.get('content-desc','')
        texts.add(label)
        if label not in labels or node.get('clickable')!='true' or node.get('enabled')!='true':
            continue
        bounds = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]',node.get('bounds',''))
        if bounds:
            left, top, right, bottom = map(int,bounds.groups())
            if right>left and bottom>top:
                modes[labels[label]] = (str((left+right)//2),str((top+bottom)//2))
    # Android WebView can expose aria-pressed as checked=false for both tabs.
    # Verify the rendered calendar content independently of the clicked button.
    active = None
    if 'Giờ' in texts:
        active = 'week'
    elif any(re.fullmatch(r'Tháng \d{1,2}, \d{4}', text) for text in texts):
        active = 'month'
    elif any('hoạt động hoàn thành' in text for text in texts):
        active = 'day'
    return modes, active


def editor_child(args):
    from PySide6.QtCore import QFileSystemWatcher, QSettings, QTimer
    from PySide6.QtWidgets import QApplication
    from editor.ui.main_window import MainWindow
    app = QApplication([])
    window = MainWindow(settings=QSettings(str(args.out.with_suffix(".ini")), QSettings.IniFormat))
    assert window.open_project(args.project.resolve())
    window.show()
    stop=args.out.with_suffix('.stop')
    if args.designer:
        window.open_live_app()
        if window.live_app is None:
            raise RuntimeError(window.console.toPlainText())
        if args.exercise:
            results=exercise_designer(window,stop)
    watcher=QFileSystemWatcher([str(stop.parent.resolve())],window)
    watcher.directoryChanged.connect(lambda _:QTimer.singleShot(600, app.quit) if stop.exists() else None)
    QTimer.singleShot(1000, lambda: args.out.with_suffix(".ready").touch())
    QTimer.singleShot(50000, app.quit)
    app.exec()
    if args.exercise:
        args.out.with_suffix('.transitions').write_text(json.dumps(results()))


def summary(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 3) if values else None


def editor_samples(args):
    import psutil
    cmd = [sys.executable, "-m", "tools.bench_lifeplan", str(args.project.resolve()), str(args.out.resolve()), "--child"]
    if args.designer:
        cmd.append("--designer")
    if args.exercise:
        cmd.append("--exercise")
    ready = args.out.with_suffix(".ready")
    ready.unlink(missing_ok=True)
    stop=args.out.with_suffix('.stop')
    stop.unlink(missing_ok=True)
    report=args.out.with_suffix('.transitions')
    if args.exercise:
        report.unlink(missing_ok=True)
    child = subprocess.Popen(cmd, cwd=ROOT)
    probes = {}
    rows = []
    try:
        for _ in range(300):
            if ready.exists():
                break
            if child.poll() is not None:
                raise RuntimeError("Editor failed to start")
            time.sleep(.1)
        else:
            raise RuntimeError("Editor startup timed out")
        time.sleep(4)
        for i in range(9):
            if child.poll() is not None:
                raise RuntimeError("Benchmark editor closed prematurely")
            processes = [psutil.Process(child.pid), *psutil.Process(child.pid).children(recursive=True)]
            readings = []
            for process in processes:
                if process.pid not in probes:
                    probes[process.pid] = ProcessMetrics(process.pid)
                readings.append(probes[process.pid].sample())
            if i:
                rows.append(dict(processes=len(processes), ram=sum(s['ram'] or 0 for s in readings),
                                 cpu=sum(s['cpu'] or 0 for s in readings),
                                 gpu=max((s['gpu'] for s in readings if s['gpu'] is not None), default=None)))
            time.sleep(1)
    finally:
        ready.unlink(missing_ok=True)
        stop.touch()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            for proc in psutil.Process(child.pid).children(recursive=True):
                proc.terminate()
            child.terminate()
            child.wait(timeout=10)
        stop.unlink(missing_ok=True)
        for probe in probes.values():
            probe.close()
    result=dict(median={k:summary(r[k] for r in rows) for k in rows[0]}, samples=rows)
    if args.exercise:
        stats=json.loads(report.read_text()) if report.exists() else transitions(0,0)
        report.unlink(missing_ok=True)
        result['transitions']=stats
        if not stats['complete']:
            result['median']={}
    return result


def android_samples(args):
    gpu=ProcessMetrics(args.emulator_pid) if args.emulator_pid else None
    try:
        return measure_android(args,gpu)
    finally:
        if gpu:
            gpu.close()


def measure_android(args,gpu):
    def adb(*words):
        return subprocess.check_output([str(args.adb), '-s', args.serial, *words], timeout=45, encoding='utf8').strip()
    if not re.fullmatch('emulator-[0-9]+', args.serial):
        raise ValueError('Use an isolated test emulator')
    assert adb('shell','getprop','ro.boot.qemu')=='1' or adb('shell','getprop','ro.kernel.qemu')=='1'
    adb('install','-r',str(args.apk))
    adb('shell','pm','clear',PKG)
    adb('shell','am','start','-W','-n',PKG+'/.LifePlanActivity')
    time.sleep(4)
    pid=adb('shell','pidof',PKG)
    procs=adb('shell','ps','-A','-o','PID,NAME').splitlines()
    renderers=[line.split()[0] for line in procs if 'com.android.webview:sandboxed_process' in line]
    if len(renderers)!=1:
        raise RuntimeError(f'Expected exactly one active renderer on isolated AVD: {renderers}')
    pids=[pid,*renderers]
    hz=int(adb('shell','getconf','CLK_TCK'))
    def ticks():
        response=adb('shell','cat',*[f'/proc/{p}/stat' for p in pids])
        return sum(sum(map(int, line.rsplit(')',1)[1].split()[11:13])) for line in response.splitlines())
    def ram():
        return sum(int(re.search(r'TOTAL PSS:\s*(\d+)',adb('shell','dumpsys','meminfo',p))[1]) for p in pids)/1024
    def calendar(expected=None):
        path=f'/sdcard/nodeengine-modes-{os.getpid()}.xml'
        for _ in range(4):
            try:
                status=adb('shell','uiautomator','dump',path)
                if path not in status:
                    time.sleep(.5)
                    continue
                xml=adb('exec-out','cat',path)
                adb('shell','rm','-f',path)
                modes, active=android_modes(xml)
            except (subprocess.CalledProcessError, ET.ParseError):
                time.sleep(.5)
                continue
            if len(modes)>=2 and active in modes and (not expected or active==expected):
                return modes, active
        return {},None
    results=[]
    checks=[]
    modes, active=calendar()
    for repeat in range(3):
        if gpu:
            gpu.gpu_engine()
        idle_start=ticks()
        start=time.monotonic()
        time.sleep(3)
        idle_cpu=(ticks()-idle_start)/hz*100/(time.monotonic()-start)
        idle_gpu=gpu.gpu_engine() if gpu else None
        adb('shell','dumpsys','gfxinfo',PKG,'reset')
        active_ticks=elapsed=attempted=confirmed=0
        gpu_samples=[]
        for _ in range(12):
            if not active:
                break
            target=next_mode(modes,active)
            attempted+=1
            if gpu:
                gpu.gpu_engine()
            start_ticks=ticks()
            start=time.monotonic()
            adb('shell','input','tap',*modes[target])
            time.sleep(.28)
            active_ticks+=ticks()-start_ticks
            elapsed+=time.monotonic()-start
            if gpu:
                gpu_samples.append(gpu.gpu_engine())
            modes, active=calendar(target)
            if active!=target:
                break
            confirmed+=1
        checks.append(transitions(attempted,confirmed,12))
        if not checks[-1]['complete']:
            break
        cpu=active_ticks/hz*100/elapsed
        active_gpu=summary(gpu_samples)
        gfx=adb('shell','dumpsys','gfxinfo',PKG,'framestats')
        valid=[]
        for group in re.findall(r'---PROFILEDATA---(.*?)---PROFILEDATA---',gfx,re.S):
            for row in csv.DictReader(group.strip().splitlines()):
                try:
                    done, start_gpu = int(row['GpuCompleted']),int(row['CommandSubmissionCompleted'])
                    dt=(done-start_gpu)/1e6
                    if row['Flags']=='0' and 0<dt<1000:
                        valid.append(dt)
                except (KeyError,ValueError,TypeError):
                    continue
        hist=re.search(r'95th gpu percentile:\s*(\d+)ms',gfx)
        results.append(dict(pssMiB=round(ram(),2), idleCpuOneCore=round(idle_cpu,2),
                            activeCpuOneCore=round(cpu,2), gpuP95ms=int(hist[1]) if hist else None,
                            validGpuFrames=len(valid),totalFrames=int(re.search(r'Total frames rendered:\s*(\d+)',gfx)[1])))
        if gpu:
            results[-1].update(emulatorIdleGpu=idle_gpu,emulatorActiveGpu=active_gpu)
    return dict(sha256=hashlib.sha256(args.apk.read_bytes()).hexdigest(),apkBytes=args.apk.stat().st_size,
                gles=next((s.strip() for s in adb('shell','dumpsys','SurfaceFlinger').splitlines() if 'GLES:' in s),''),
                transitions=checks, complete=len(results)==3,
                median={k:summary(row[k] for row in results) for k in results[0]} if len(results)==3 else {},
                samples=results)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--child',action='store_true')
    parser.add_argument('--designer',action='store_true')
    parser.add_argument('--exercise',action='store_true')
    parser.add_argument('--apk',type=Path)
    parser.add_argument('--android-only',action='store_true')
    parser.add_argument('--emulator-pid',type=int,help='Optional Windows PID of the selected AVD QEMU host for WDDM usage')
    parser.add_argument('--adb',type=Path,default=ROOT/'.work/mobile-tools/sdk/platform-tools/adb.exe')
    parser.add_argument('--serial',default='emulator-5580')
    args=parser.parse_args()
    if args.exercise and not args.designer:
        parser.error('--exercise requires --designer')
    if args.child:
        editor_child(args)
    else:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        if args.android_only and not args.apk:
            parser.error('--android-only requires --apk')
        result={} if args.android_only else {'editor':editor_samples(args)}
        if args.apk:
            result['android']=android_samples(args)
        args.out.write_text(json.dumps(result,indent=2),encoding='utf8')
        print({k:v['median'] for k,v in result.items()})
