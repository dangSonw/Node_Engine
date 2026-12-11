/* Export indexed, self-contained glTF 2.0 meshes with original vertex colours. */
exports.encodeGLB=function encodeGLB(name,mesh,origin){
    const n=mesh.vertices.length/11, min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];
    const vertex=Buffer.alloc(n*28);
    for(let i=0;i<n;i++){
        const start=i*11;
        for(let j=0;j<3;j++){
            const p=mesh.vertices[start+j]-origin[j];
            min[j]=Math.min(min[j],p);max[j]=Math.max(max[j],p);
            vertex.writeFloatLE(p,i*28+j*4);
            vertex.writeFloatLE(mesh.vertices[start+3+j],i*28+12+j*4);
            let s=Math.max(0,Math.min(1,mesh.vertices[start+6+j]));
            if(name==='lake-basin') s=Math.min(1,.12+2.05*s);
            if(name.startsWith('spruce-')){
                const light=Math.max(0,.45*mesh.vertices[start+3]+.75*mesh.vertices[start+4]-.38*mesh.vertices[start+5]);
                s*=.84+.7*light;
                s=Math.min(1,s+[.025,.047,.052][j]);
            }
            vertex[i*28+24+j]=Math.round(255*(s<=.04045?s/12.92:((s+.055)/1.055)**2.4));
        }
        vertex[i*28+27]=mesh.bedDepth?Math.round(255*mesh.bedDepth[i]):255;
    }
    const wide=n>65535, indexSize=wide?4:2, length=mesh.indices.length*indexSize;
    const index=Buffer.alloc(Math.ceil(length/4)*4);
    mesh.indices.forEach((v,i)=>wide?index.writeUInt32LE(v,4*i):index.writeUInt16LE(v,2*i));
    let bin=Buffer.concat([vertex,index]);
    const doc={asset:{version:'2.0',generator:'Willowmere mesh authoring'},scene:0,scenes:[{nodes:[0]}],
        nodes:[{name,mesh:0}],meshes:[{name,primitives:[{attributes:{POSITION:0,NORMAL:1,COLOR_0:2},indices:3,material:0}]}],
        materials:[{name,doubleSided:true,pbrMetallicRoughness:{metallicFactor:0,roughnessFactor:.82}}],
        buffers:[{byteLength:bin.length}],bufferViews:[
            {buffer:0,byteOffset:0,byteLength:vertex.length,byteStride:28,target:34962},
            {buffer:0,byteOffset:vertex.length,byteLength:length,target:34963}],
        accessors:[{bufferView:0,byteOffset:0,componentType:5126,count:n,type:'VEC3',min,max},
            {bufferView:0,byteOffset:12,componentType:5126,count:n,type:'VEC3'},
            {bufferView:0,byteOffset:24,componentType:5121,normalized:true,count:n,type:'VEC4'},
            {bufferView:1,componentType:wide?5125:5123,count:mesh.indices.length,type:'SCALAR'}]};
    if(name==='camera-guide'){
        doc.extensionsUsed=['KHR_materials_unlit'];
        doc.materials[0].extensions={KHR_materials_unlit:{}};
    }
    bin=require("./detail-texture.cjs").addDetailTexture(doc,bin,mesh,name);
    const json=Buffer.from(JSON.stringify(doc)), padded=Buffer.alloc(Math.ceil(json.length/4)*4,32);
    json.copy(padded);
    const header=Buffer.alloc(20),tail=Buffer.alloc(8);
    header.write('glTF'); header.writeUInt32LE(2,4);header.writeUInt32LE(28+padded.length+bin.length,8);
    header.writeUInt32LE(padded.length,12);header.write('JSON',16);
    tail.writeUInt32LE(bin.length);tail.write('BIN\0',4);
    return Buffer.concat([header,padded,tail,bin]);
};
