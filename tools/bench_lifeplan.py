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

from editor.core.process_metrics import ProcessMetrics

ROOT = Path(__file__).resolve().parents[1]
PKG = "vn.lifeplan.calendar"


def editor_child(args):
    from PySide6.QtCore import QFileSystemWatcher, QSettings, QTimer
    from PySide6.QtWidgets import QApplication
    from editor.ui.main_window import MainWindow
    app = QApplication([])
    window = MainWindow(settings=QSettings(str(args.out.with_suffix(".ini")), QSettings.IniFormat))
    assert window.open_project(args.project.resolve())
    window.show()
    if args.designer:
        window.open_live_app()
        if window.live_app is None:
            raise RuntimeError(window.console.toPlainText())
        if args.exercise:
            taps=iter(['week','month','day']*100)
            tick=QTimer(window)
            tick.setInterval(400)
            tick.timeout.connect(lambda:window.live_app.page.runJavaScript(
                f'document.querySelector(\'[data-action="mode"][data-value="{next(taps)}"]\')?.click()'))
            tick.start()
    stop=args.out.with_suffix('.stop')
    watcher=QFileSystemWatcher([str(stop.parent.resolve())],window)
    watcher.directoryChanged.connect(lambda _:app.quit() if stop.exists() else None)
    QTimer.singleShot(1000, lambda: args.out.with_suffix(".ready").touch())
    QTimer.singleShot(50000, app.quit)
    app.exec()


def summary(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 3) if values else None


def editor_samples(args):
    import psutil
    cmd = [sys.executable, "-m", "tools.bench_lifeplan", str(args.project), str(args.out), "--child"]
    if args.designer:
        cmd.append("--designer")
    if args.exercise:
        cmd.append("--exercise")
    ready = args.out.with_suffix(".ready")
    ready.unlink(missing_ok=True)
    stop=args.out.with_suffix('.stop')
    stop.unlink(missing_ok=True)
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
    return dict(median={k:summary(r[k] for r in rows) for k in rows[0]}, samples=rows)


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
    adb('shell','wm','size','1080x2460')
    adb('shell','wm','density','440')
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
    results=[]
    for repeat in range(3):
        if gpu:
            gpu.gpu_engine()
        idle_start=ticks()
        start=time.monotonic()
        time.sleep(3)
        idle_cpu=(ticks()-idle_start)/hz*100/(time.monotonic()-start)
        idle_gpu=gpu.gpu_engine() if gpu else None
        adb('shell','dumpsys','gfxinfo',PKG,'reset')
        start_ticks=ticks()
        if gpu:
            gpu.gpu_engine()
        start=time.monotonic()
        # Tabs Day, Week, Month, Day on a fixed 1080x2460 portrait screen.
        for x in (540,885,175)*4:
            adb('shell','input','tap',str(x),'317')
            time.sleep(.28)
        cpu=(ticks()-start_ticks)/hz*100/(time.monotonic()-start)
        active_gpu=gpu.gpu_engine() if gpu else None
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
                median={k:summary(row[k] for row in results) for k in results[0]}, samples=results)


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
