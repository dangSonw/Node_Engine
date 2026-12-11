/* Offline mesh authoring only. The native player reads the exported glTF files. */
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.resolve(__dirname,'..');
const output = path.join(process.argv[3] || root,'assets','models');
fs.mkdirSync(output,{recursive:true});
const sources=['state','mesh','world','trees','meadow'].map(
    name=>fs.readFileSync(path.join(__dirname,'geometry',name+'.js'),'utf8'));
const M=vm.runInNewContext(sources.join('\n')+'\nMere;');
const {random,world,Mesh,trees,meadow,clamp}=M;
const {encodeGLB}=require('./write-glb.cjs');
const entities=[], models=[];
function model(id,mesh,origin=[0,0,0]) {
    const file='assets/models/'+id+'.glb';
    fs.writeFileSync(path.join(output,id+'.glb'),encodeGLB(id,mesh,origin));
    models.push(file);
}
function entity(id,name,modelID,position,scale=[1,1,1],rotation=[0,0,0],parent,tags) {
    const e={id,name,position,scale,rotation};
    if(modelID) e.mesh='assets/models/'+modelID+'.glb';
    if(parent) e.parent=parent;
    if(tags) e.tags=tags;
    entities.push(e);return e;
}
function group(id,name){entity(id,name,null,[0,0,0]);}
function place(id,label,type,x,z,k,angle,parent,offset=0) {
    return entity(id,label,type,[x,world.height(x,z)+offset,z],[k,k,k],[0,angle,0],parent);
}
const rng=random(32391),span=(a,b)=>a+(b-a)*rng();
const bed=new Mesh();world.bed(bed);
model('lake-basin',bed);
for(const coarse of [false,true]) {
    const mountains=world.ridges(coarse);
    for(let i=0;i<mountains.vertices.length;i+=11){
        const a=mountains.vertices, snow=M.smooth(14,26,a[i+1]+3*M.noise(a[i]*.25,a[i+2]*.2))*M.smooth(.40,.88,a[i+4]+a[i+3]*.42);
        for(let j=0;j<3;j++) a[i+6+j]=M.mix(a[i+6+j],[.97,.92,.87][j],snow);
    }
    model(coarse?'alpine-ridges-far':'alpine-ridges',mountains);
}
group('land','Terrain and water');
entity('bed','Lake basin and banks','lake-basin',[0,0,0],undefined,undefined,'land');
entity('ridges','Mountain ridges','alpine-ridges',[0,0,0],undefined,undefined,'land');
const water=new Mesh();
for(let j=0;j<=74;j++)for(let i=0;i<=90;i++){
    const x=-19+37*i/90,z=-26+36*j/74;
    (water.bedDepth??=[]).push(clamp(-world.height(x,z)/4,0,1));
    const a=water.vertex([x,0,z],[0,1,0],[.13,.36,.38]);
    if(i && j) water.quad(a-92,a-1,a,a-91);
}
model('water-surface',water,[-.5,0,-8]);entity('lake','Lake surface','water-surface',[-.5,0,-8],undefined,undefined,'land');
group('trees','Trees');
for(let i=0;i<3;i++){
    const m=new Mesh();trees.spruce(m,0,0,0,4,random(860+i));model('spruce-'+(i+1),m);
    const far=new Mesh();
    trees.spruce(far,0,0,0,4,random(860+i),false,true);
    model('spruce-far-'+(i+1),far);
    const hero=new Mesh();trees.spruce(hero,0,0,0,4,random(860+i),true);model('spruce-close-'+(i+1),hero);
}
for(let i=0;i<2;i++){
    const m=new Mesh(), h=world.height(0,0);
    trees.birch(m,0,0,i?6.1:7.8,i?-.23:1.05,i?891:554);
    model('birch-'+(i+1),m,[0,h,0]);
}
for(const [i,[x,z,k,type]] of [[-6.1,2.2,1,1],[-6.45,2.3,1,2],[8.2,-.9,.9,1],[-12,-6,1,2]].entries())
    place('birch_'+i,'Birch '+(i+1),'birch-'+type,x,z,k,i*43,'trees');
for(const [i,[x,z,h]] of [[-5.62,-8.58,4.9],[-6.92,-8.91,3.1],[-4.67,-8.9,2.45],[-7.68,-8.8,1.83]].entries())
    place('island_pine_'+i,'Island spruce '+(i+1),'spruce-close-'+(1+i%3),x,z,h/4,i*63,'trees');
for(let i=0;i<215;i++){
    const x=span(-43,43),z=span(-46,15);
    if(world.shore(x,z)<1.2 || (z>-9 && Math.abs(x)<11))continue;
    place('forest_'+i,'Forest spruce '+(i+1),'spruce-'+(i%3+1),x,z,span(.54,1.51),span(0,360),'trees');
}
group('stones','Shore stones');
for(let i=0;i<3;i++){
    const m=new Mesh();world.stone(m,0,0,0,1,.6,.79,93+i);model('granite-'+(i+1),m);
}
for(const [i,[x,z,r]] of [[-4.7,5.2,1],[-3.9,4.9,.43],[4.7,4.35,.9],[-4.69,-7.26,1.25],[-5.92,-8,1.22],[-3.38,-7.72,.69],[-2.85,-8.26,.5],[-4.28,-7.48,.83],[-6.72,-7.14,.7],[6.5,3.8,.57],[-10,-1,1.3],[9.7,-11,1.25],[-8.3,-17,1.5]].entries())
    place('rock_'+i,'Shore boulder '+(i+1),'granite-'+(i%3+1),x,z,r,i*47,'stones');
for(let i=0;i<900;i++){
    const x=span(-18,18),z=span(-25,9);
    if(Math.abs(world.shore(x,z))>.64)continue;
    place('pebble_'+i,'Pebble '+i,'granite-'+(i%3+1),x,z,span(.07,.29),span(0,360),'stones');
}
group('meadow','Flowers and grasses');
const species=['lupine','daisy','buttercup','cattail','grass'];
function plant(mesh,type,p,r){
    if(type==='lupine') meadow.lupine(mesh,p,.54+.37*r(),r);
    else if(type==='cattail') meadow.reeds(mesh,p,r);
    else if(type==='grass'){
        for(let j=0;j<12;j++){
            const a=M.tau*r(),s=.09+.21*r();
            mesh.leaf(p,M.add(p,[Math.cos(a)*s,.21+r()*.24,Math.sin(a)*s]),.015,a+1.57,[.30,.46,.15],0,.06);
        }
    }else meadow.daisy(mesh,p,.30+.30*r(),r,type==='daisy');
}
for(const [index,type] of species.entries()){
    const m=new Mesh(),r=random(147+index);
    plant(m,type,[0,0,0],r);model(type,m);
    const patch=new Mesh(),count=type==='grass'?94:20;
    for(let j=0;j<count;j++){
        const angle=r()*M.tau,radius=Math.sqrt(r())*(type==='grass'?1.16:.60);
        plant(patch,type,[radius*Math.cos(angle),0,radius*Math.sin(angle)],r);
    }
    model(type+'-patch',patch);
    const distant=new Mesh(), farRandom=random(147+index);
    for(let j=0;j<Math.ceil(count/3);j++) {
        const angle=farRandom()*M.tau, radius=Math.sqrt(farRandom())*(type==='grass'?1.16:.60);
        plant(distant,type,[radius*Math.cos(angle),0,radius*Math.sin(angle)],farRandom);
    }
    model(type+'-patch-far',distant);
}
function clump(id,label,type,x,z,k,angle,single=false){
    const e=place(id,label,single?type:type+'-patch',x,z,k,angle,'meadow',-.022);
    e.tags=['wind'];
}
for(const [i,type] of species.entries()){
    const x=-2.24+i*.52,z=6.82+.32*Math.sin(i);
    clump('specimen_'+type,type+' specimen',type,x,z,1,0,true);
}
for(let i=0;i<550;i++){
    const x=span(-18,18),z=span(-23,11.4),d=world.shore(x,z);
    if(d<.1 || d>4.2 || world.height(x,z)<.01)continue;
    const type=species[i%5]; clump('flora_'+i,type+' bed '+i,type,x,z,span(.7,1.16),span(0,360));
}
for(const [i,[x,z]] of [[-3.35,5.4],[-3.9,4.9],[-2.9,5.7],[-2.1,6.5],[2.7,6.9],[3.7,5.7],[6.4,3.8],[-5.6,2.9],[7.2,3.3],[-4.5,5.7]].entries()){
    clump('near_flower_'+i,'Foreground flowers '+(i+1),species[i%3],x,z,1.1,i*31);
}
const lilies=new Mesh();meadow.pads(lilies,random(662));
model('lily-colonies',lilies);entity('lilies','Water lilies','lily-colonies',[0,0,0],undefined,undefined,'land');
// One editable parent marks the position of the extra lily rosette spawned by the graph.
const rosette=new Mesh();
for(let k=0;k<22;k++){
    const a=k*2.4,s=k<11?.095:.065;
    rosette.leaf([0,.014,0],[s*Math.cos(a),k<11?.075:.11,s*Math.sin(a)],.023,a+1.57,[.98,.72+.008*k,.79],0,0,5);
}
model('lily-blossom',rosette);
entity('lily_bloom','Water lily blossom','lily-blossom',[-2.7,.05,2.1],undefined,undefined,'land');
entity('lily_marker','Blossom spawn point',null,[-2.15,.045,2.3],undefined,undefined,'land');
const floor={vertices:[],triangles:[]};
// Editor-only camera outline. Its entity keeps its lens when the graph hides its mesh.

for(let j=0;j<=44;j++)for(let i=0;i<=46;i++){
    const x=i-23,z=j-29,index=j*47+i;
    floor.vertices.push([x,Math.round(world.height(x,z)*1000)/1000,z]);
    if(i&&j) floor.triangles.push([index-48,index-1,index],[index-48,index,index-47]);
}
const destination=process.argv[2];
if(!destination) throw Error('Pass an intermediate scene geometry JSON path');
fs.writeFileSync(destination,JSON.stringify({entities,models,floor,startGround:world.height(0,10.8)}));
