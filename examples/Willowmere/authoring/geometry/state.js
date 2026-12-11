const Mere = (() => {
    const tau = 2 * Math.PI;
    function random(seed) {
        return () => {
            seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
            return seed / 4294967296;
        };
    }
    const mix = (a, b, t) => a + (b - a) * t;
    const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
    function smooth(a, b, x) {
        const t = clamp((x - a) / (b - a));
        return t * t * (3 - 2 * t);
    }
    function noise(x, z) {
        function hash(i, j) {
            let h = Math.imul(i, 374761393) + Math.imul(j, 668265263);
            h = Math.imul(h ^ (h >>> 13), 1274126177);
            return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
        }
        const i = Math.floor(x), j = Math.floor(z);
        return mix(mix(hash(i,j), hash(i+1,j), smooth(0,1,x-i)),
                   mix(hash(i,j+1), hash(i+1,j+1), smooth(0,1,x-i)), smooth(0,1,z-j));
    }
    const scale = (v, k) => v.map(x => x * k);
    const add = (a,b) => a.map((x,i) => x + b[i]);
    const sub = (a,b) => a.map((x,i) => x - b[i]);
    const unit = v => scale(v, 1 / (Math.hypot(...v) || 1));
    const cross = (a,b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
    return { tau, mix, clamp, smooth, random, noise, scale, add, sub, unit, cross,
        sun: unit([0.345, 0.225, -1]), period: 5, running: true };
})();
