Mere.trees = (() => {
    const {tau,random,mix,scale,add,unit,noise} = Mere;
    function spruce(mesh,x,y,z,h,rng,detailed=false,coarse=false) {
        const tint=rng(), green=[.095+tint*.072,.19+tint*.12,.142+tint*.075];
        mesh.branch([x,y,z],[x,y+h,z],h*.034,.009,[.265,.23,.18],3,6);
        // Overlapping scalloped whorls give the crown mass even at thumbnail size.
        const tiers=coarse?7:detailed?6:10, sides=coarse?7:13, rotation=rng()*tau;
        for(let j=0;j<tiers;j++) {
            const t=j/tiers, level=.12+t*.86;
            const radius=(detailed?.56:1)*h*(.17+.06*rng())*(1-t)*(.82+.18*Math.sin(t*Math.PI));
            const apex=mesh.vertex([x,y+h*Math.min(1.02,level+.27),z],[.3,.8,-.3],scale(green,1.2),0,2);
            const ring=[];
            for(let k=0;k<sides*2;k++){
                const a=k*tau/(sides*2)+rotation+j*.62;
                const tip=k%2===0, r=radius*(tip?1:.61)*(.8+.32*rng());
                const yy=y+h*(level+(tip?-.04:.01)*(.45+rng()*.7));
                ring.push(mesh.vertex([x+r*Math.cos(a),yy,z+r*Math.sin(a)],
                    unit([Math.cos(a),.40,Math.sin(a)]),scale(green,(tip?.91:.65)+.22*rng()),0,2));
            }
            for(let k=0;k<ring.length;k++) mesh.tri(apex,ring[k],ring[(k+1)%ring.length]);
        }
        if(coarse) return;
        const distant=z < -22 || Math.abs(x)>24;
        const count=Math.round((detailed?68:distant?19:32)+h*1.6), phase=rng()*tau;
        for(let j=0;j<count;j++) {
            const t=(j+rng()*.5)/count, a=j*2.39996+phase+rng()*.34;
            const r=h*(.24+.14*rng())*Math.pow(1-t,.78)*Math.min(1,.63+4*t);
            const base=[x,y+h*(.07+.92*t),z], dir=[Math.cos(a),0,Math.sin(a)];
            const side=[-dir[2],0,dir[0]], pt=(d,w,up)=>[base[0]+dir[0]*d+side[0]*w,base[1]+up,base[2]+dir[2]*d+side[2]*w];
            const col=scale(green,.68+.38*rng()+.24*t), n=unit([dir[0],.65,dir[2]]);
            const root=mesh.vertex(base,n,scale(col,.63),0,2);
            const mid=mesh.vertex(pt(r*.49,0,-r*.09),n,col,0,2);
            const width=r*(.23+.12*rng());
            for(const sign of [-1,1]) {
                const elbow=mesh.vertex(pt(r*.45,sign*width,-.22*r),n,scale(col,.83),0,2);
                mesh.tri(root,mid,elbow);
                if(detailed) {
                    const tip=pt(r*1.05,width*sign*.12,.04*r);
                    mesh.branch(base,tip,.014,.003,[.19,.14,.09],3,4);
                    for(let twig=1;twig<=8;twig++) {
                        const f=twig/10, reach=width*(1-f*.70)*sign;
                        const stem=pt(f*r,0,-.06*r);
                        const end=pt((f+.18)*r,reach,-.17*r);
                        mesh.branch(stem,end,.007,.002,[.15,.16,.09],3,3);
                        for(let needle=0;needle<5;needle++) {
                            const t=needle/5;
                            const foot=stem.map((v,k)=>mix(v,end[k],t));
                            const spray=pt((f+.17*t+.11)*r,reach*(t+.43),r*(-.11-.19*t));
                            mesh.leaf(foot,spray,.018*(1-.45*t),a+sign*.65,scale(col,1.3+.2*t),0,0,2);
                        }
                    }
                }
                const sprays=distant?2:5;
                for(let k=0;k<sprays;k++) {
                    const f=.12+k*.76/sprays, w=width*(1-f)*sign;
                    const a0=mesh.vertex(pt(f*r,0,-r*.09),n,col,0,2);
                    const a1=mesh.vertex(pt((f+.18)*r,0,-r*.07),n,col,0,2);
                    const needle=mesh.vertex(pt((f+.28)*r,w*1.45,-r*(.12+.21*(1-f))),n,scale(col,1.14),0,2);
                    mesh.tri(a0,a1,needle);
                }
            }
        }
    }
    function birch(mesh,x,z,h,lean,seed) {
        const rng=random(seed), y=Mere.world.height(x,z);
        const trunk=t=>[x+lean*t+.20*Math.sin(3*t),y+h*t,z-.38*t];
        for(let i=0;i<8;i++) mesh.branch(trunk(i/8),trunk((i+1)/8),h*.020*(1-i/8)+.018,
            h*.020*(1-(i+1)/8)+.018,[.72,.70,.58],8,10);
        for(let i=0;i<34;i++) {
            const t=.28+.68*rng(), angle=i*2.4+rng(), start=trunk(t);
            const extent=h*(.14+.23*rng())*(1-.5*t);
            const elbow=add(start,[Math.cos(angle)*extent*.47,extent*.40,Math.sin(angle)*extent*.47]);
            const end=add(start,[Math.cos(angle)*extent,extent*(.18+.44*rng()),Math.sin(angle)*extent]);
            mesh.branch(start,elbow,h*.008,.022,[.49,.46,.34],8);
            mesh.branch(elbow,end,.024,.008,[.30,.29,.19],3,5,0,.045);
            for(let k=0;k<7;k++) {
                const a=angle+(rng()-.5)*2.8, len=extent*(.22+.43*rng());
                const fork=end.map((v,j)=>mix(elbow[j],v,.12+.88*k/7));
                const twig=add(fork,[Math.cos(a)*len,len*(.1+.36*rng()),Math.sin(a)*len]);
                mesh.branch(fork,twig,.011,.003,[.30,.29,.17],3,4,.025,.075);
                for(let q=0;q<15;q++) {
                    const u=rng(), s=a+(rng()-.5)*3.8, leaf=.09+.12*rng();
                    const base=twig.map((v,j)=>mix(fork[j],v,u));
                    base[0]+=(rng()-.5)*.25; base[2]+=(rng()-.5)*.25;
                    const endLeaf=add(base,[leaf*Math.cos(s),-leaf*(.22+.83*rng()),leaf*Math.sin(s)]);
                    const c=scale([.39+.12*rng(),.49+.12*rng(),.13],.75+.33*rng());
                    mesh.leaf(base,endLeaf,leaf*.33,s+Math.PI/2,c,.07,.13,9);
                }
            }
        }
    }
    return {spruce,birch};
})();
