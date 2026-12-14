"use strict";

class MeshRenderer {
    constructor(canvas) {
        const gl = canvas.getContext('webgl2', {antialias: true, alpha: false});
        if (!gl) throw new Error('WebGL 2 is unavailable');
        this.gl = gl;
        const program = gl.createProgram();
        function attach(type, source) {
            const shader = gl.createShader(type);
            gl.shaderSource(shader, source);
            gl.compileShader(shader);
            if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
            gl.attachShader(program, shader);
            gl.deleteShader(shader);
        }
        attach(gl.VERTEX_SHADER, `#version 300 es
            layout(location=0) in vec3 position;
            layout(location=1) in vec2 uv;
            uniform vec3 center, right, up, depth;
            uniform float pointSize;
            out vec3 world;
            out vec2 texCoord;
            void main() {
                vec3 p = position - center;
                gl_Position = vec4(dot(p,right), dot(p,up), dot(p,depth), 1.);
                gl_PointSize = pointSize;
                world = position;
                texCoord = uv;
            }`);
        attach(gl.FRAGMENT_SHADER, `#version 300 es
            precision highp float;
            uniform vec3 color;
            uniform bool shaded;
            uniform bool grid;
            in vec3 world;
            in vec2 texCoord;
            out vec4 outputColor;
            void main() {
                vec3 normal = normalize(cross(dFdx(world), dFdy(world)));
                float light = 0.55 + 0.45 * max(0., dot(normal, normalize(vec3(-0.5,1,0.4))));
                vec3 surface = color;
                if (grid && shaded) {
                    vec2 cell = floor(texCoord * 8.);
                    float dark = mod(cell.x + cell.y, 2.);
                    surface = mix(vec3(.92, .95, 1.), vec3(.14, .35, .49), dark);
                    if (mod(cell.x, 8.) == 0.) surface = vec3(.98,.42,.31);
                    if (mod(cell.y, 8.) == 0.) surface = vec3(.24,.86,.63);
                }
                outputColor = vec4(shaded ? surface * light : surface, 1.);
            }`);
        gl.linkProgram(program);
        if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
        gl.useProgram(program);
        this.uniform = {};
        for (const name of ['center', 'right', 'up', 'depth', 'pointSize', 'color', 'shaded', 'grid']) {
            this.uniform[name] = gl.getUniformLocation(program, name);
        }
        this.positions = gl.createBuffer();
        this.uv = gl.createBuffer();
        this.faces = gl.createBuffer();
        this.edges = gl.createBuffer();
        this.selected = gl.createBuffer();
        gl.clearColor(.09, .13, .17, 1);
        gl.enable(gl.DEPTH_TEST);
        gl.depthFunc(gl.LEQUAL);
    }

    load(points, edges, groups, faces) {
        const gl = this.gl;
        // Selection uses welded points. Draw independent vertices at UV seams.
        this.copies = Array.from({length: points.length / 3}, () => []);
        const vertices = new Float32Array(3 * groups.length);
        groups.forEach((group, i) => {
            this.copies[group].push(i);
            vertices.set(points.subarray(3 * group, 3 * group + 3), 3 * i);
        });
        gl.bindBuffer(gl.ARRAY_BUFFER, this.positions);
        gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.DYNAMIC_DRAW);
        gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
        gl.enableVertexAttribArray(0);
        const lines = edges.map(i => this.copies[i][0]);
        for (const [buffer, indices] of [[this.edges, lines], [this.faces, faces]]) {
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffer);
            gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW);
        }
        this.faceCount = faces.length;
        this.edgeCount = edges.length;
    }

    checker(coordinates) {
        const gl = this.gl;
        gl.uniform1i(this.uniform.grid, coordinates ? 1 : 0);
        if (!coordinates) {
            gl.disableVertexAttribArray(1);
            return;
        }
        gl.bindBuffer(gl.ARRAY_BUFFER, this.uv);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(coordinates), gl.DYNAMIC_DRAW);
        gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 0, 0);
        gl.enableVertexAttribArray(1);
    }

    update(index, point) {
        const gl = this.gl;
        gl.bindBuffer(gl.ARRAY_BUFFER, this.positions);
        for (const copy of this.copies[index]) gl.bufferSubData(gl.ARRAY_BUFFER, 12 * copy, point);
    }

    draw(camera, selection) {
        const gl = this.gl;
        const {canvas} = gl;
        const width = Math.round(canvas.clientWidth * devicePixelRatio);
        const height = Math.round(canvas.clientHeight * devicePixelRatio);
        if (!width || !height) return;
        if (canvas.width !== width || canvas.height !== height) {
            canvas.width = width;
            canvas.height = height;
        }
        gl.viewport(0, 0, width, height);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        camera.orient();
        const u = this.uniform;
        gl.uniform3fv(u.center, camera.center);
        const [halfWidth, halfHeight, halfDepth] = camera.limits;
        gl.uniform3fv(u.right, camera.right.map(v => v / halfWidth));
        gl.uniform3fv(u.up, camera.up.map(v => v / halfHeight));
        gl.uniform3fv(u.depth, camera.front.map(v => -v / halfDepth));
        gl.uniform1f(u.pointSize, 10 * devicePixelRatio);
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.faces);
        gl.uniform1i(u.shaded, 1);
        gl.uniform3f(u.color, .29, .77, .84);
        gl.enable(gl.POLYGON_OFFSET_FILL);
        gl.polygonOffset(1, 1);
        gl.drawElements(gl.TRIANGLES, this.faceCount, gl.UNSIGNED_INT, 0);
        gl.disable(gl.POLYGON_OFFSET_FILL);
        gl.uniform1i(u.shaded, 0);
        gl.uniform3f(u.color, .08, .22, .3);
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.edges);
        gl.drawElements(gl.LINES, this.edgeCount, gl.UNSIGNED_INT, 0);
        if (selection.length) {
            gl.disable(gl.DEPTH_TEST);
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.selected);
            const indices = Uint32Array.from(selection, i => this.copies[i][0]);
            gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.DYNAMIC_DRAW);
            gl.uniform3f(u.color, 1., .59, .21);
            if (selection.length === 3) gl.drawElements(gl.TRIANGLES, 3, gl.UNSIGNED_INT, 0);
            if (selection.length === 2) gl.drawElements(gl.LINES, 2, gl.UNSIGNED_INT, 0);
            gl.drawElements(gl.POINTS, selection.length, gl.UNSIGNED_INT, 0);
            gl.enable(gl.DEPTH_TEST);
        }
    }
}
