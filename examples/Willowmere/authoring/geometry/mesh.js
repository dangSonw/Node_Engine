Mere.Mesh = class {
    constructor() { this.vertices=[]; this.indices=[]; }
    vertex(point, normal, color, bend=0, kind=0) {
        const index=this.vertices.length/11;
        this.vertices.push(...point,...normal,...color,bend,kind);
        return index;
    }
    tri(a,b,c) { this.indices.push(a,b,c); }
    quad(a,b,c,d) { this.indices.push(a,b,c,a,c,d); }

    // Tapered stems and limbs share a continuous ring around the centre line.
    branch(a,b,r0,r1,color,kind=3,sides=6,bend0=0,bend1=0) {
        const {add,scale,sub,cross,unit,tau}=Mere;
        const axis=unit(sub(b,a));
        const side=unit(cross(axis, Math.abs(axis[1])>.9?[0,0,1]:[0,1,0]));
        const front=cross(axis,side);
        const first=this.vertices.length/11;
        for(let i=0;i<sides;i++) {
            const angle=tau*i/sides;
            const normal=add(scale(side,Math.cos(angle)),scale(front,Math.sin(angle)));
            this.vertex(add(a,scale(normal,r0)),normal,color,bend0,kind);
            this.vertex(add(b,scale(normal,r1)),normal,color,bend1,kind);
        }
        for(let i=0;i<sides;i++) {
            const j=first+2*i, k=first+2*((i+1)%sides);
            this.quad(j,k,k+1,j+1);
        }
    }

    // A folded lanceolate blade, curved in its growth direction.
    leaf(base, tip, width, heading, color, bend0, bend1, kind=4) {
        const {add,scale,sub,unit,mix}=Mere;
        const lateral=[Math.cos(heading)*width,0,Math.sin(heading)*width];
        const mid=base.map((v,i)=>mix(v,tip[i],.52));
        mid[1]+=.10*Math.hypot(...sub(tip,base));
        const n=unit([-.36*Math.sin(heading),.88,.36*Math.cos(heading)]);
        const a=this.vertex(base,n,scale(color,.72),bend0,kind);
        const b=this.vertex(add(mid,lateral),n,color,mix(bend0,bend1,.5),kind);
        const c=this.vertex(tip,n,scale(color,1.13),bend1,kind);
        const d=this.vertex(sub(mid,lateral),n,scale(color,.89),mix(bend0,bend1,.5),kind);
        this.quad(a,b,c,d);
    }
};
