"use strict";

// Clip a segment (or a single point when a === b) to the orthographic view
// before measuring its distance from the cursor in the image plane.
function visibleDistance(projected, a, b, cursor, limits) {
    let start = 0, end = 1;
    for (let axis = 0; axis < 3; ++axis) {
        const value = projected[a + axis] + cursor[axis];
        const delta = projected[b + axis] - projected[a + axis];
        const limit = limits[axis];
        if (delta === 0) {
            if (Math.abs(value) > limit) return Infinity;
            continue;
        }
        const low = (-limit - value) / delta;
        const high = (limit - value) / delta;
        start = Math.max(start, Math.min(low, high));
        end = Math.min(end, Math.max(low, high));
        if (start > end) return Infinity;
    }
    const x = projected[a], y = projected[a + 1];
    const dx = projected[b] - x, dy = projected[b + 1] - y;
    const length = dx * dx + dy * dy;
    const t = length ? Math.max(start, Math.min(end, -(x * dx + y * dy) / length)) : start;
    return Math.hypot(x + t * dx, y + t * dy);
}

class OrbitCamera {
    constructor(canvas) {
        this.canvas = canvas;
        this.yaw = 0.68;
        this.pitch = 0.46;
    }

    fit(points) {
        const low = points.slice(0, 3);
        const high = points.slice(0, 3);
        for (let i = 0; i < points.length; i++) {
            low[i % 3] = Math.min(low[i % 3], points[i]);
            high[i % 3] = Math.max(high[i % 3], points[i]);
        }
        this.center = low.map((v, i) => (v + high[i]) / 2);
        this.radius = Math.hypot(...low.map((v, i) => high[i] - v)) * 0.56;
        this.zoom = 1;
    }

    orient() {
        const s = Math.sin(this.yaw), c = Math.cos(this.yaw);
        const u = Math.sin(this.pitch), v = Math.cos(this.pitch);
        this.right = [c, 0, -s];
        this.up = [-s * u, v, -c * u];
        this.front = [s * v, u, c * v];
        const {clientWidth, clientHeight} = this.canvas;
        this.scale = this.zoom * Math.min(clientWidth, clientHeight) / (2 * this.radius);
        this.limits = [clientWidth / (2 * this.scale), clientHeight / (2 * this.scale), this.radius * 16];
    }

    offset(dx, dy) {
        return this.right.map((value, i) => (value * dx - this.up[i] * dy) / this.scale);
    }

    pick(points, faces, edges, mode, x, y) {
        // Projection is orthographic. Interpolate front depth to pick the nearest
        // visible triangle, then the nearest of its vertices or edge segments.
        const px = (x - this.canvas.clientWidth / 2) / this.scale;
        const py = (this.canvas.clientHeight / 2 - y) / this.scale;
        if (Math.abs(px) > this.limits[0] || Math.abs(py) > this.limits[1]) return null;
        const projected = new Float64Array(points.length);
        for (let i = 0; i < points.length; i += 3) {
            const dx = points[i] - this.center[0];
            const dy = points[i + 1] - this.center[1];
            const dz = points[i + 2] - this.center[2];
            projected[i] = dx * this.right[0] + dz * this.right[2] - px;
            projected[i + 1] = dx * this.up[0] + dy * this.up[1] + dz * this.up[2] - py;
            projected[i + 2] = dx * this.front[0] + dy * this.front[1] + dz * this.front[2];
        }
        let hit = -1, depth = -Infinity;
        const cross = (a, b) => projected[a] * projected[b + 1] - projected[b] * projected[a + 1];
        for (let i = 0; i < faces.length; i += 3) {
            const a = faces[i] * 3, b = faces[i + 1] * 3, c = faces[i + 2] * 3;
            const wa = cross(b, c), wb = cross(c, a), wc = cross(a, b);
            const area = wa + wb + wc;
            if (!area || wa / area < -1e-6 || wb / area < -1e-6 || wc / area < -1e-6) continue;
            const z = (wa * projected[a + 2] + wb * projected[b + 2] + wc * projected[c + 2]) / area;
            if (Math.abs(z) <= this.limits[2] && z > depth) {
                hit = i;
                depth = z;
            }
        }
        if (hit < 0 || mode === 'Face') return hit < 0 ? null : hit / 3;
        let best = Infinity, first, second;
        const cursor = [px, py, 0];
        for (let i = 0; i < 3; ++i) {
            const a = faces[hit + i];
            const b = mode === 'Edge' ? faces[hit + (i + 1) % 3] : a;
            const distance = visibleDistance(projected, 3 * a, 3 * b, cursor, this.limits);
            if (distance < best) {
                best = distance;
                first = a;
                second = b;
            }
        }
        if (first === undefined) return null;
        if (mode === 'Vertex') return first;
        for (let i = 0; i < edges.length; i += 2) {
            if (edges[i] === Math.min(first, second) && edges[i + 1] === Math.max(first, second)) return i / 2;
        }
        return null;
    }
}
