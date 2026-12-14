"use strict";

const canvas = document.querySelector('canvas');
const camera = new OrbitCamera(canvas);
let renderer, editor, points, faces, edges;
let mode = 'Vertex', selection = [], gesture = null;

function redraw() {
    if (points) renderer.draw(camera, selection);
}

const viewport = {
    load(vertices, edgePairs, groups, triangles) {
        points = new Float32Array(vertices);
        edges = new Uint32Array(edgePairs);
        const indices = new Uint32Array(triangles);
        faces = indices.map(i => groups[i]);
        renderer.load(points, edges, groups, indices);
        this.fit();
    },
    checker(coordinates) {
        renderer.checker(coordinates);
        redraw();
    },
    fit() {
        camera.fit(points);
        redraw();
    },
    select(kind, indices) {
        mode = kind;
        selection = indices;
        redraw();
    },
    update(indices, values) {
        indices.forEach((index, i) => {
            points.set(values.slice(3 * i, 3 * i + 3), 3 * index);
            renderer.update(index, points.subarray(3 * index, 3 * index + 3));
        });
        redraw();
    },
};

new QWebChannel(qt.webChannelTransport, channel => {
    editor = channel.objects.editor;
    try {
        renderer = new MeshRenderer(canvas);
        editor.ready(true);
    } catch (error) {
        console.error(error);
        editor.ready(false);
    }
});

new ResizeObserver(redraw).observe(canvas);
canvas.addEventListener('contextmenu', event => event.preventDefault());
canvas.addEventListener('wheel', event => {
    event.preventDefault();
    if (gesture || !points) return;
    camera.zoom = Math.max(.1, Math.min(100, camera.zoom * Math.exp(-event.deltaY * .001)));
    redraw();
}, {passive: false});

canvas.addEventListener('pointerdown', event => {
    if (!points || gesture || ![0, 2].includes(event.button)) return;
    const {clientX: x, clientY: y} = event;
    const orbit = event.button === 2;
    let hit;
    if (!orbit) {
        hit = camera.pick(points, faces, edges, mode, x, y);
        if (hit === null) return;
        if (mode === 'Vertex') selection = [hit];
        if (mode === 'Edge') selection = Array.from(edges.subarray(2 * hit, 2 * hit + 2));
        if (mode === 'Face') selection = Array.from(faces.subarray(3 * hit, 3 * hit + 3));
        editor.drag(mode, hit, 0, 0, 0);
        redraw();
    }
    canvas.setPointerCapture(event.pointerId);
    gesture = {x, y, orbit, hit, yaw: camera.yaw, pitch: camera.pitch, id: event.pointerId, mode, selection};
});

function preview(offset) {
    for (const index of gesture.selection) {
        const point = points.slice(3 * index, 3 * index + 3);
        point.forEach((v, i) => point[i] = v + offset[i]);
        renderer.update(index, point);
    }
}

canvas.addEventListener('pointermove', event => {
    if (!gesture || event.pointerId !== gesture.id) return;
    const dx = event.clientX - gesture.x, dy = event.clientY - gesture.y;
    if (gesture.orbit) {
        camera.yaw = gesture.yaw - dx * .01;
        camera.pitch = Math.max(-1.56, Math.min(1.56, gesture.pitch + dy * .01));
    } else {
        preview(camera.offset(dx, dy));
    }
    redraw();
});

function finish(event) {
    if (!gesture || event.pointerId !== gesture.id) return;
    if (!gesture.orbit) {
        preview([0, 0, 0]);
        const dx = event.clientX - gesture.x, dy = event.clientY - gesture.y;
        if (event.type === 'pointerup' && gesture.mode === mode && Math.hypot(dx, dy) > 2) {
            editor.drag(mode, gesture.hit, ...camera.offset(dx, dy));
        }
    }
    gesture = null;
    redraw();
}
canvas.addEventListener('pointerup', finish);
canvas.addEventListener('lostpointercapture', finish);
