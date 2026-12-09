for (const widget of document.querySelectorAll('[ne-telemetry]')) {
    const source = widget.querySelector('textarea');
    const file = widget.querySelector('input[type=file]');
    const alarm = widget.querySelector('input[type=number]');
    const [load, play] = widget.querySelectorAll('input[type=button]');
    const seek = widget.querySelector('input[type=range]');
    const gauge = widget.querySelector('progress');
    const status = widget.querySelector('[role=status]');
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 600 100');
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'Recorded values over time');
    const trace = document.createElementNS(svg.namespaceURI, 'polyline');
    trace.setAttribute('stroke', '#75dfc6');
    trace.setAttribute('stroke-width', '2');
    trace.setAttribute('fill', 'none');
    const cursor = document.createElementNS(svg.namespaceURI, 'line');
    cursor.setAttribute('stroke', '#f7c17c');
    cursor.setAttribute('y1', '0');
    cursor.setAttribute('y2', '100');
    svg.append(trace, cursor);
    widget.querySelector('.plot').replaceChildren(svg);
    let samples = [], minimum = 0, maximum = 0, index = 0, frame = 0;
    let generation = 0;
    function stop() {
        cancelAnimationFrame(frame);
        frame = 0;
        play.value = 'Play';
    }
    function x(time) {
        const duration = samples[samples.length - 1][0] - samples[0][0];
        return duration ? 600 * (time - samples[0][0]) / duration : 300;
    }
    function fraction(value) {
        return maximum > minimum ? (value - minimum) / (maximum - minimum) : .5;
    }
    function select(i) {
        if (!samples.length) return;
        index = i;
        seek.value = String(i);
        const [time, value] = samples[i];
        cursor.setAttribute('x1', x(time));
        cursor.setAttribute('x2', x(time));
        gauge.value = fraction(value);
        gauge.setAttribute('aria-label', 'Value ' + value);
        const high = Number.isFinite(alarm.valueAsNumber) && value >= alarm.valueAsNumber;
        status.classList.toggle('alarm', high);
        status.textContent = time + ' s  ·  ' + value + (high ? '  ·  High alarm' : '');
    }
    function importSamples() {
        ++generation;
        stop();
        try {
            const rows = source.value.trim().split(/\r?\n/);
            if (/^\s*time\s*,\s*value\s*$/i.test(rows[0])) rows.shift();
            if (!rows.length || rows.length > 4096) throw Error('Enter 1–4096 rows of time,value.');
            let previous = -Infinity;
            const next = rows.map((row, i) => {
                const fields = row.split(',').map(s => s.trim());
                const [time, value] = fields.map(Number);
                if (fields.length !== 2 || fields.includes('') || ![time, value].every(Number.isFinite)
                    || time <= previous || Math.abs(time) > 1e12 || Math.abs(value) > 1e30) {
                    throw Error('Invalid sample on row ' + (i + 1) + '. Use increasing seconds and numeric values.');
                }
                previous = time;
                return [time, value];
            });
            samples = next;
            const values = samples.map(s => s[1]);
            minimum = Math.min(...values);
            maximum = Math.max(...values);
            trace.setAttribute('points', samples.map(([t,v]) => x(t) + ',' + (95 - 90 * fraction(v))).join(' '));
            seek.max = String(samples.length - 1);
            seek.disabled = play.disabled = samples.length < 2;
            select(0);
        } catch (error) {
            samples = [];
            trace.removeAttribute('points');
            seek.disabled = play.disabled = true;
            gauge.value = 0;
            status.classList.remove('alarm');
            status.textContent = error.message;
        }
        cursor.style.display = samples.length ? '' : 'none';
    }
    play.onclick = () => {
        if (frame) { stop(); return; }
        if (index === samples.length - 1) select(0);
        const origin = performance.now();
        const start = samples[index][0];
        play.value = 'Pause';
        function tick(now) {
            const time = start + (now - origin) / 1000;
            let next = index;
            while (next + 1 < samples.length && samples[next + 1][0] <= time) ++next;
            if (next !== index) select(next);
            if (index + 1 < samples.length) frame = requestAnimationFrame(tick);
            else stop();
        }
        frame = requestAnimationFrame(tick);
    };
    load.onclick = importSamples;
    seek.oninput = () => { stop(); select(Number(seek.value)); };
    alarm.oninput = () => select(index);
    file.onchange = async () => {
        const active = ++generation;
        const item = file.files[0];
        if (!item) return;
        stop();
        if (item.size > 1024 * 1024) { status.textContent = 'CSV exceeds 1 MiB.'; return; }
        try {
            const data = await item.text();
            if (active !== generation) return;
            source.value = data;
            importSamples();
        } catch { if (active === generation) status.textContent = 'Could not read this CSV.'; }
    };
    document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
    importSamples();
}
