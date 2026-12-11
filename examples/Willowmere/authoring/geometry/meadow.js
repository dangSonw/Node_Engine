Mere.meadow = (() => {
    const {tau,random,mix,scale,add,noise,smooth,unit} = Mere;
    function daisy(mesh,foot,h,rng,cream) {
        const drift=(rng()-.5)*.22, head=add(foot,[drift,h,(rng()-.5)*.10]);
        const c=scale([.31,.44,.16],.85+rng()*.3), bend=h*.15;
        mesh.branch(foot,head,.009,.004,c,4,4,0,bend);
        for(let j=0;j<3;j++) {
            const a=rng()*tau, p=head.map((v,i)=>mix(foot[i],v,.2+j*.16));
            mesh.leaf(p,add(p,[.115*Math.cos(a),.065,.115*Math.sin(a)]),.024,a+1.57,c,bend*.3,bend*.6);
        }
        const radius=(cream?.083:.066)*(.77+.55*rng()), theta=rng()*tau;
        const normal=unit([.15+.4*Math.cos(theta),.73,.32+.45*Math.sin(theta)]);
        const u=unit(Mere.cross(normal,[0,0,1])), v=Mere.cross(normal,u);
        const pt=(a,r,e)=>head.map((x,i)=>x+r*(u[i]*Math.cos(a)+v[i]*Math.sin(a))+e*normal[i]);
        const petals=cream?12:6, phase=rng()*tau;
        for(let j=0;j<petals;j++) {
            const a=tau*j/petals+phase, w=(cream?.19:.43);
            const tint=cream?[.98,.955,.82]:[1,.66+.15*rng(),.12];
            const center=mesh.vertex(pt(a,.18*radius,.002),normal,scale(tint,.90),bend,5);
            const l=mesh.vertex(pt(a-w,radius*.72,.014),normal,tint,bend,5);
            const r=mesh.vertex(pt(a+w,radius*.71,.013),normal,tint,bend,5);
            const end=mesh.vertex(pt(a,radius*(.93+.14*rng()),.007),normal,tint,bend,5);
            mesh.quad(center,l,end,r);
        }
        const core=mesh.vertex(add(head,scale(normal,.018)),normal,[1,.71,.14],bend,5);
        const ring=[];
        for(let j=0;j<10;j++) ring.push(mesh.vertex(pt(tau*j/10,radius*.25,.005),normal,[.85,.44,.065],bend,5));
        for(let j=0;j<10;j++) mesh.tri(core,ring[j],ring[(j+1)%10]);
    }
    function lupine(mesh,foot,h,rng) {
        const lean=(rng()-.5)*.22, bend=h*.16;
        const stem=t=>add(foot,[lean*t*t,h*t,.055*t*t]);
        const green=[.235,.375,.225];
        mesh.branch(foot,stem(1),.012,.003,green,4,5,0,bend);
        for(let i=0;i<4;i++) {
            const at=stem(.13+i*.09), a=rng()*tau;
            const palm=add(at,[.11*Math.cos(a),.035,.11*Math.sin(a)]);
            mesh.branch(at,palm,.006,.003,green,4,3,bend*.2,bend*.3);
            for(let j=0;j<6;j++) {
                const b=a+(j-2.5)*.66;
                mesh.leaf(palm,add(palm,[.12*Math.cos(b),.045,.12*Math.sin(b)]),.021,b+1.57,green,bend*.3,bend*.45);
            }
        }
        const hue=rng(), base=hue<.75?[.48,.34,.74]:[.74,.41,.64];
        for(let j=0;j<40;j++) {
            const t=j/40, a=j*2.4, s=h*(.073-.047*t), p=stem(.49+.51*t);
            const dir=[Math.cos(a),0,Math.sin(a)], end=add(p,[dir[0]*s,s*.84,dir[2]*s]);
            const n=unit([dir[0],.52,dir[2]]), col=base.map((k,i)=>mix(k,[.86,.77,.93][i],.12+.55*t+.18*rng()));
            const tip=mesh.vertex(end,n,col,bend*(.5+.5*t),5);
            const b=mesh.vertex(p,n,scale(base,.66),bend*(.5+.5*t),5);
            const side=[-dir[2]*s*.54,0,dir[0]*s*.54], mid=add(p,scale(dir,s*1.13));
            const l=mesh.vertex(add(mid,side),n,col,bend*(.5+.5*t),5);
            const r=mesh.vertex(Mere.sub(mid,side),n,scale(col,.9),bend*(.5+.5*t),5);
            mesh.quad(b,l,tip,r);
        }
    }
    function reeds(mesh,foot,rng) {
        const h=.42+.64*rng(), a=rng()*tau, stem=add(foot,[.14*Math.cos(a),h,.14*Math.sin(a)]);
        mesh.branch(foot,stem,.012,.006,[.50,.49,.235],4,4,0,.14);
        const end=add(stem,[.015,.13+.05*rng(),0]);
        mesh.branch(stem,end,.020,.017,[.32,.225,.13],3,7,.14,.17);
        for(let i=0;i<5;i++) {
            const a=rng()*tau,l=.22+rng()*.3;
            mesh.leaf(foot,add(foot,[l*Math.cos(a),h*.8,l*Math.sin(a)]),.018,a+1.57,[.32,.43,.185],0,.095);
        }
    }
    function pads(mesh,rng) {
        for(const [cx,cz,count] of [[-2.7,2.1,21],[3.4,1.1,14],[-7,-5,27],[1,-13,12]]) {
            for(let j=0;j<count;j++) {
                const a=rng()*tau, r=Math.sqrt(rng())*1.4;
                const x=cx+Math.cos(a)*r, z=cz+Math.sin(a)*r*.58;
                if(Mere.world.height(x,z)>-.09) continue;
                const radius=.065+.105*rng(), rot=rng()*tau, y=.027+rng()*.013;
                const center=mesh.vertex([x,y,z],[0,1,0],[.19,.33,.16],0,7);
                let prev;
                for(let k=0;k<=13;k++) {
                    const b=rot+(tau-.38)*k/13;
                    const col=scale([.34,.47,.26],.86+.15*rng());
                    const idx=mesh.vertex([x+radius*Math.cos(b),y+.014,z+radius*.9*Math.sin(b)],[0,1,0],col,0,7);
                    if(k) mesh.tri(center,prev,idx);
                    prev=idx;
                }
                if(j%9===0) for(let k=0;k<18;k++) {
                    const b=k*2.4,l=k<9?.084:.058;
                    mesh.leaf([x,y+.018,z],[x+l*Math.cos(b),y+(k<9?.068:.098),z+l*Math.sin(b)],.023,b+1.57,[.98,.72+.012*k,.79],0,0,5);
                }
            }
        }
    }
    return {daisy,lupine,reeds,pads};
})();
