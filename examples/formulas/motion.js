// Time inputs are in seconds. Angles are in radians.
export const saturate = x => Math.min(1, Math.max(0, x));

export function fade(t) {
    const x = saturate(t);
    return x * x * (3 - 2 * x);
}

export function pulse(seconds, hertz, phase) {
    return 0.5 + 0.5 * Math.sin(seconds * hertz * 2 * Math.PI + phase);
}

export function damp(current, target, rate, dt) {
    return target + (current - target) * Math.exp(-rate * dt);
}

export function parallax(camera, center, depth) {
    return depth > 0 ? (camera - center) / depth : 0;
}
