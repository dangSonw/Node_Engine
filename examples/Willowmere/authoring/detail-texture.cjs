// Small, seamless albedo tiles embedded in the corresponding glTF.
const {deflateSync,crc32}=require('node:zlib');
const fs=require('node:fs'), path=require('node:path');
function chunk(label,data) {
    const name=Buffer.from(label), out=Buffer.alloc(12+data.length);
    out.writeUInt32BE(data.length);name.copy(out,4);data.copy(out,8);
    out.writeUInt32BE(crc32(Buffer.concat([name,data])),8+data.length);
    return out;
}
function tile(bark,normal=false) {
    const size=256, stride=1+size*3, raw=Buffer.alloc(size*stride);
    let seed=bark?37291:57017;
    const rng=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
    const pixel=(x,y,channels)=>{
        const i=((y+size)%size)*stride+1+((x+size)%size)*3;
        for(let j=0;j<3;j++)raw[i+j]=Math.max(0,Math.min(255,channels[j]));
    };
    for(let y=0;y<size;y++) for(let x=0;x<size;x++) {
        const grain=rng(),v=bark?214+grain*31:176+grain*57;
        pixel(x,y,bark?[v+9,v+8,v]:[v+6,v,v-8]);
    }
    for(let i=0;i<(bark?110:4200);i++) {
        const x=Math.floor(rng()*size), y=Math.floor(rng()*size), d=rng();
        const length=bark?3+Math.floor(d*d*25):1+Math.floor(d*6);
        for(let k=0;k<length;k++) {
            const shade=bark?(.28+.4*Math.abs(2*k/length-1))*220:122+d*105;
            pixel(x+k,y+Math.round(bark?Math.sin(k*.2)*.6:-k*.45),[shade,shade+(bark?0:11),shade-17]);
        }
    }
    // Leaves share the primitive with bark and sample a plain white texel.
    if(bark)for(let y=0;y<6;y++)for(let x=0;x<6;x++)pixel(x,y,[255,255,255]);
    if(normal) {
        const heights=Buffer.from(raw);
        const h=(x,y)=>heights[((y+size)%size)*stride+1+((x+size)%size)*3+1]/255;
        for(let y=0;y<size;y++) for(let x=0;x<size;x++) {
            const dx=h(x-1,y)-h(x+1,y),dy=h(x,y-1)-h(x,y+1);
            const len=Math.hypot(dx,dy,1);
            pixel(x,y,[dx,dy,1].map(n=>Math.round(127.5*(1+n/len))));
        }
    }
    const header=Buffer.alloc(13);header.writeUInt32BE(size);header.writeUInt32BE(size,4);
    header[8]=8;header[9]=2;
    return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),chunk('IHDR',header),
                          chunk('IDAT',deflateSync(raw)),chunk('IEND',Buffer.alloc(0))]);
}
exports.addDetailTexture=function(doc,bin,mesh,name) {
    const bark=name.startsWith('birch-');
    if(!bark && name!=='lake-basin' && !name.startsWith('granite-'))return bin;
    const ground=name==='lake-basin';
    const scan=kind=>fs.readFileSync(path.join(__dirname,'materials','aerial-grass-'+kind+'.jpg'));
    const n=mesh.vertices.length/11,coords=Buffer.alloc(n*8),png=ground?scan('color'):tile(bark);
    const mimeType=ground?'image/jpeg':'image/png';
    for(let i=0;i<n;i++){
        const offset=i*11,[x,y,z]=mesh.vertices.slice(offset,offset+3);
        const trunk=mesh.vertices[offset+10]===8;
        const u=bark?(trunk?x*.85+z*.39:.012):(x+.32*y)*(ground?.13:1.7);
        const v=bark?(trunk?y*1.4:.012):(z+.47*y)*(ground?.13:1.7);
        coords.writeFloatLE(u,i*8);coords.writeFloatLE(v,i*8+4);
    }
    doc.bufferViews.push({buffer:0,byteOffset:bin.length,byteLength:coords.length,target:34962},
                         {buffer:0,byteOffset:bin.length+coords.length,byteLength:png.length});
    doc.accessors.push({bufferView:2,componentType:5126,count:n,type:'VEC2'});
    doc.meshes[0].primitives[0].attributes.TEXCOORD_0=4;
    doc.images=[{bufferView:3,mimeType}];
    doc.textures=[{source:0}];
    doc.materials[0].pbrMetallicRoughness.baseColorTexture={index:0};
    const normal=ground?scan('normal'):tile(bark,true), pad=Buffer.alloc((4-png.length%4)%4);
    const offset=bin.length+coords.length+png.length+pad.length;
    doc.bufferViews.push({buffer:0,byteOffset:offset,byteLength:normal.length});
    doc.images.push({bufferView:4,mimeType});
    doc.textures.push({source:1});
    doc.materials[0].normalTexture={index:1,scale:bark?.62:.78};
    doc.buffers[0].byteLength=offset+normal.length;
    return Buffer.concat([bin,coords,png,pad,normal,Buffer.alloc((4-normal.length%4)%4)]);
};
