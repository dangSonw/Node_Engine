Mere.world = (() => {
    const {noise, mix, smooth, clamp, random, scale, unit, tau} = Mere;
    function shore(x,z) {
        const wave=.075*Math.sin(x*.42+z*.28)+.046*Math.cos(x*.73-z*.44);
        const basin=(Math.hypot((x+1.1)/15.4,(z+7.8)/14.4)-1+wave)*13;
        // Small headlands frame an opening through the reeds at the camera.
        const bluff=2.2-Math.hypot((x+6.15)*.96,(z-2.65)*.64);
        const east=2.45-Math.hypot((x-8.15)*.84,(z-.25)*.58);
        const near=1.2-Math.hypot((x+2.8)*.90,(z-6.0)*.62);
        const island=1.55-Math.hypot((x+5.6)*.49,(z+8.6)*.97);
        return Math.max(basin,bluff,east,near,island);
    }
    function height(x,z) {
        const d=shore(x,z);
        const bank=(1-Math.exp(-Math.max(0,d)*.45))*(.63+1.3*noise(x*.23,z*.23));
        return bank + Math.min(d,0)*.28 + .12*(noise(x*.89,z*.89)-.5)
            + smooth(1,15,d)*(1.3*noise(x*.12,z*.14)+1.8*noise(x*.065,z*.08));
    }
    function grid(mesh,x0,x1,z0,z1,cols,rows,sample,kind) {
        const start=mesh.vertices.length/11;
        for(let j=0;j<=rows;j++) for(let i=0;i<=cols;i++) {
            const x=mix(x0,x1,i/cols), z=mix(z0,z1,j/rows);
            const {y,n,c}=sample(x,z);
            mesh.vertex([x,y,z],n,c,0,kind);
        }
        // Keep nearby triangles adjacent in the GPU index buffer for cluster culling.
        for(let z=0;z<rows;z+=16) for(let x=0;x<cols;x+=16) {
            for(let j=z+1;j<=Math.min(rows,z+16);j++) for(let i=x+1;i<=Math.min(cols,x+16);i++) {
                const a=start+j*(cols+1)+i;
                mesh.quad(a-cols-2,a-1,a,a-cols-1);
            }
        }
    }
    function bed(mesh) {
        grid(mesh,-52,52,-57,16,300,210,(x,z)=>{
            const y=height(x,z), d=shore(x,z);
            const n=unit([height(x-.09,z)-height(x+.09,z),.18,height(x,z-.09)-height(x,z+.09)]);
            const dirt=[.47,.405,.28], meadow=[.34,.415,.18];
            const c=dirt.map((v,i)=>mix(v,meadow[i],smooth(.1,1.25,d)));
            return {y,n,c:scale(c,.73+.38*noise(x*.9,z*.9)+.19*noise(x*3,z*3))};
        },0);
    }
    function ridge(mesh,z0,z1,amplitude,peaks,baseColor,coarse) {
        function relief(x,z) {
            const u=(z-z0)/(z1-z0);
            let main=0;
            for(const [cx,cy,halfWidth,along] of peaks) {
                const sx=(x-cx)/halfWidth, sz=(u-along)/.69;
                const angle=Math.atan2(sz,sx);
                const spur=1+.19*Math.cos(5*angle+cx)+.09*Math.cos(3*angle-cx);
                const radius=Math.hypot(sx,sz)*spur;
                main=Math.max(main,cy*Math.max(0,1-radius));
            }
            const strata=1-Math.abs(2*noise(x*.067+z*.031,z*.12)-1);
            const ridge=1-Math.abs(2*noise(x*.22+z*.085,z*.095)-1);
            const edge=Math.sin(Math.PI*clamp(u));
            return -2 + main + edge*amplitude*(.06+.48*strata+.34*ridge+.16*noise(x*.53,z*.24));
        }
        grid(mesh,-155,155,z0,z1,coarse?124:310,coarse?24:58,(x,z)=>{
            const y=relief(x,z), e=.42;
            const n=unit([relief(x-e,z)-relief(x+e,z),2*e,relief(x,z-e)-relief(x,z+e)]);
            return {y,n,c:baseColor};
        },6);
    }
    function stone(mesh,x,y,z,rx,ry,rz,seed) {
        const rng=random(seed), rings=6, sides=13, start=mesh.vertices.length/11;
        const angle=rng()*tau, tint=rng();
        const bands=Array.from({length:sides},()=>.84+rng()*.27);
        for(let j=0;j<=rings;j++) for(let i=0;i<sides;i++) {
            const phi=j*Math.PI/rings, theta=tau*i/sides+angle+.12*Math.sin(phi*2);
            const r=bands[i]*(.93+.11*rng()), u=Math.sin(phi)*Math.cos(theta)*r;
            const v=Math.cos(phi), w=Math.sin(phi)*Math.sin(theta)*r;
            const n=unit([u/rx,v/ry,w/rz]), moss=smooth(.55,.85,v)*(.1+.6*rng());
            const c=[.41+tint*.08,.413+tint*.06,.40+tint*.045].map((k,j)=>mix(k,[.38,.43,.22][j],moss));
            mesh.vertex([x+rx*(u+.14*v),y+ry*(v+.12*u),z+rz*w],n,scale(c,.8+.22*rng()),0,1);
            if(j) {
                const a=start+j*sides+i, b=start+j*sides+(i+1)%sides;
                mesh.quad(a,b,b-sides,a-sides);
            }
        }
    }
    function ridges(coarse=false) {
        const mountains=new Mere.Mesh();

        ridge(mountains,-155,-90,9,[[-103,33,56,.51],[-46,28,36,.46],[-27,36,31,.56],
            [-6,22,21,.57],[18,16,28,.4],[67,25,55,.5],[100,31,45,.45]],[.44,.47,.51],coarse);
        ridge(mountains,-96,-48,6,[[-79,16,46,.42],[-38,12,40,.42],[-8,7,34,.52],
            [20,4,23,.53],[53,12,42,.58],[84,17,44,.46]],[.27,.36,.38],coarse);
        return mountains;
    }
    return {height,shore,ridges,bed,stone};
})();
