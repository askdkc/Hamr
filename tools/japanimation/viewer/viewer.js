import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

const $ = id=>document.getElementById(id);
const pressed=(element,value)=>element.setAttribute('aria-pressed',String(value));
const d2r=THREE.MathUtils.degToRad;

async function start(){
  const scene=new THREE.Scene();
  const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true,powerPreference:'high-performance'});
  renderer.outputColorSpace=THREE.SRGBColorSpace;
  renderer.setClearColor(0,0);
  $('scene').append(renderer.domElement);
  const canvas=renderer.domElement;
  canvas.tabIndex=0;
  canvas.setAttribute('aria-label','立体モデル。ドラッグで回転、ホイールやピンチで拡大。矢印キーでも回転できます。');
  const camera=new THREE.OrthographicCamera(-.3,.3,.3,-.3,.01,10);
  const orbit=new OrbitControls(camera,canvas);
  orbit.enableDamping=true;
  orbit.dampingFactor=.115;
  orbit.minPolarAngle=.09;orbit.maxPolarAngle=Math.PI-.09;
  orbit.rotateSpeed=.81;
  orbit.zoomToCursor=true;
  orbit.zoomSpeed=1.1;
  orbit.minZoom=.62;orbit.maxZoom=4.5;
  orbit.autoRotateSpeed=-1.7;
  orbit.panSpeed=.83;
  const origin=new THREE.Vector3(-.003,.211,-.002);
  orbit.cursor.copy(origin);
  orbit.maxTargetRadius=.32;
  let dirty=true,clay=false,high=true;
  function home(){
    orbit.autoRotate=false;
    orbit.enableDamping=false;
    orbit.update();
    orbit.target.copy(origin);
    camera.position.setFromSphericalCoords(1.3,d2r(83.5),d2r(-10)).add(origin);
    camera.zoom=1;camera.updateProjectionMatrix();camera.lookAt(origin);
    orbit.update();orbit.enableDamping=true;dirty=true;
  }
  function size(){
    const w=innerWidth,h=innerHeight;
    renderer.setPixelRatio(Math.min(Math.max(devicePixelRatio,1.36),2.25,Math.sqrt(5e6/(w*h))));
    renderer.setSize(w,h);
    const small=w<=730,wide=h<=520;
    const top=wide?12:small?83:Math.max(22,h*.036);
    const bottom=wide?17:small?132:Math.max(115,h*.122);
    const scale=Math.max(.437/Math.max(120,h-top-bottom),.353/Math.max(160,w-(wide?166:20)));
    const dy=(top-bottom)*.5*scale;
    camera.top=h*.5*scale+dy;camera.bottom=-h*.5*scale+dy;
    camera.right=w*.5*scale;camera.left=-camera.right;
    camera.updateProjectionMatrix();dirty=true;
  }
  home();size();
  window.addEventListener('resize',size);
  const ambient=new THREE.HemisphereLight(0xfffaff,0xe4e9ff,1.58);
  scene.add(ambient);
  const light=(col,energy,x,y,z)=>{
    const l=new THREE.DirectionalLight(col,energy); l.position.set(x,y,z);scene.add(l);return l;
  };
  const key=light(0xffedd8,1.72,-2,3,3);
  const rim=light(0xffce99,2.05,-3,3,-3);
  const blue=light(0xc8dcff,1.08,4,1,-2);
  const contact=new THREE.Mesh(new THREE.PlaneGeometry(.48,.39),
    new THREE.ShaderMaterial({
      depthWrite:false,transparent:true,
      vertexShader:'varying vec2 q;void main(){q=uv-.5; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
      fragmentShader:'varying vec2 q; void main(){float r=length(q); float a=.24*exp(-15.*r*r)+.37*(1.-smoothstep(.249,.315,r));gl_FragColor=vec4(.06,.11,.2,a);}'
    }));
  contact.rotation.x=-Math.PI/2;contact.position.set(-.0075,-.0003,.0057);scene.add(contact);
  const marble=new THREE.MeshStandardMaterial({color:0xe1ded8,roughness:.8,metalness:0,side:THREE.DoubleSide});
  const collection=[];
  const cache=new Map();
  function shade(src,bright){
    const k=src.uuid+bright;
    if(cache.has(k))return cache.get(k);
    const name=src.name;
    const m=src.clone();
    m.side=THREE.DoubleSide;
    if(m.map){
      m.map.anisotropy=Math.min(renderer.capabilities.getMaxAnisotropy(),8);
      m.map.colorSpace=THREE.SRGBColorSpace;
    }
    const face=src.userData.hasThroat||/Iris|Smile|Cheek/i.test(name);
    const silk=/Silk|Midnight|locks|Edge|Ultramarine/.test(name);
    if(face||m.map){
      const glow=bright?(face?.93:silk?.76:.69):(face?.38:.23);
      const diffuse=bright?(face?.125:silk?.4:.42):.75;
      m.emissiveMap=m.map;
      m.emissive.copy(m.color).multiplyScalar(glow);
      m.emissiveIntensity=1;
      m.color.multiplyScalar(diffuse);
      m.metalness=0; m.roughness=face?.96:.8;
    }else if(silk){
      m.roughness=.62;
      m.emissive.copy(m.color).multiplyScalar(bright?.27:.08);
      m.color.multiplyScalar(bright?.83:.93);
    }else if(m.metalness>.14){
      m.metalness=Math.min(.56,m.metalness);
      m.emissive.copy(m.color).multiplyScalar(.22);
    }
    const mask=src.userData.paintMask;
    if(mask || (silk && bright)){
      m.onBeforeCompile=shader=>{
        if(mask){
          const vert='attribute float _paint;varying float pigmentWeight;'+(face?'attribute float _throat;varying float neckWeight;':'');
          shader.vertexShader=vert+'\n'+shader.vertexShader.replace('#include <begin_vertex>',
            '#include <begin_vertex>\n pigmentWeight=_paint;'+(face?'neckWeight=_throat;':''));
          shader.fragmentShader='varying float pigmentWeight;'+(face?'varying float neckWeight;':'')+'\n'+shader.fragmentShader;
          const flat=face?'vec3(1.,.565,.365)':'vec3(.0168,.0145,.0369)';
          const sample='mix('+flat+',texture2D(map,vMapUv).rgb,smoothstep(.01,.99,pigmentWeight))'+(face?'*mix(vec3(1.),vec3(.77,.52,.49),neckWeight)':'');
          shader.fragmentShader=shader.fragmentShader.replace('#include <map_fragment>','vec3 brushColor='+sample+'; diffuseColor.rgb*=brushColor;')
            .replace('#include <emissivemap_fragment>','totalEmissiveRadiance*=brushColor;');
        }
        if(silk&&bright)shader.fragmentShader=shader.fragmentShader.replace('#include <opaque_fragment>',
          'float sunRim=pow(max(dot(normal,normalize(vec3(-.72,.65,.13))),0.),9.); outgoingLight+=vec3(.245,.133,.052)*sunRim;\n#include <opaque_fragment>');
      };
      m.customProgramCacheKey=()=>[mask,face,silk,bright].join('-');
    }
    cache.set(k,m);return m;
  }
  function relight(){
    for(const {mesh,original} of collection)mesh.material=clay?marble:shade(original,high);
    ambient.intensity=clay?1.14:high?1.58:1.44;
    key.intensity=clay?2.1:1.72;
    rim.intensity=clay?1.18:high?2.05:1.52;
    blue.intensity=clay?.84:1.08;
    pressed($('clay'),clay);pressed($('light'),high&&!clay);
    $('clay').title=clay?'カラーに戻す':'白い模型に切り替え';$('clay').setAttribute('aria-label',$('clay').title);
    dirty=true;
  }
  function spin(on){
    orbit.autoRotate=on;
    pressed($('spin'),on);
    $('spin').querySelector('span').textContent=on?'一時停止':'自動回転';
    $('spin').setAttribute('aria-label',on?'一時停止':'自動回転');
    dirty=true;
  }
  function zoom(factor){
    const from=camera.zoom;
    const z=THREE.MathUtils.clamp(from*factor,orbit.minZoom,orbit.maxZoom);
    const offset=new THREE.Vector3(0,.138,0).multiplyScalar((z-from)/Math.max(1,from*z));
    orbit.target.add(offset);camera.position.add(offset);
    if(z<=1){const delta=origin.clone().sub(orbit.target);orbit.target.add(delta);camera.position.add(delta);}
    camera.zoom=z;camera.updateProjectionMatrix();orbit.update();dirty=true;
  }
  $('spin').onclick=()=>spin(!orbit.autoRotate);
  $('reset').onclick=()=>{spin(false);home();};
  $('plus').onclick=()=>zoom(1.24);
  $('minus').onclick=()=>zoom(1/1.24);
  $('clay').onclick=()=>{clay=!clay;relight();};
  $('light').onclick=()=>{high=clay||!high;clay=false;relight();};
  const swatches=document.querySelectorAll('.swatch');
  swatches.forEach(button=>button.onclick=()=>{
    document.body.classList.remove('warm','night');
    if(button.dataset.bg)document.body.classList.add(button.dataset.bg);
    swatches.forEach(b=>pressed(b,b===button));
  });
  if(!document.fullscreenEnabled&&!document.webkitFullscreenEnabled){
    $('full').previousElementSibling.hidden=true;
    $('full').hidden=true;
  }
  $('full').onclick=async ()=>{
    const el=document.documentElement;
    if(document.fullscreenElement||document.webkitFullscreenElement){
      await (document.exitFullscreen||document.webkitExitFullscreen).call(document);
    }else await (el.requestFullscreen||el.webkitRequestFullscreen).call(el);
  };
  function fullChange(){
    const on=Boolean(document.fullscreenElement||document.webkitFullscreenElement);
    document.body.classList.toggle('full',on);
    $('full').title=on?'全画面を終了':'全画面';
    $('full').setAttribute('aria-label',$('full').title);
    size();
  }
  document.addEventListener('fullscreenchange',fullChange);
  document.addEventListener('webkitfullscreenchange',fullChange);
  canvas.addEventListener('dblclick',()=>{if(camera.zoom>1.5)home();else zoom(1.75);spin(false);});
  orbit.addEventListener('start',()=>spin(false));
  orbit.addEventListener('change',()=>{dirty=true;});
  document.addEventListener('keydown',event=>{
    if(event.altKey||event.ctrlKey||event.metaKey)return;
    const k=event.key;
    if((k===' '||k==='Enter')&&event.target.tagName==='BUTTON')return;
    if(k===' ')spin(!orbit.autoRotate);
    else if(k==='r'||k==='R')$('reset').click();
    else if(k==='+'||k==='=')zoom(1.19);
    else if(k==='-')zoom(1/1.19);
    else if(k.startsWith('Arrow')){
      spin(false);
      const a=new THREE.Spherical().setFromVector3(camera.position.clone().sub(orbit.target));
      if(k==='ArrowLeft'||k==='ArrowRight')a.theta+=k==='ArrowLeft'?-.12:.12;
      else a.phi+=k==='ArrowUp'?-.09:.09;
      camera.position.setFromSpherical(a.makeSafe()).add(orbit.target);orbit.update();dirty=true;
    }else return;
    event.preventDefault();
  });
  // The single embedded GLB is unpacked directly into memory, including all textures.
  const tag=$('model');
  const binary=atob(tag.textContent.trim());
  tag.remove();
  const bytes=new Uint8Array(binary.length);
  for(let i=0;i<bytes.length;i++)bytes[i]=binary.charCodeAt(i);
  const input=await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
  const {scene:sculpt}=await new GLTFLoader().parseAsync(input,'');
  sculpt.updateMatrixWorld(true);
  const box=new THREE.Box3().setFromObject(sculpt);
  const extent=box.getSize(new THREE.Vector3());
  const center=box.getCenter(new THREE.Vector3());
  const scale=Math.min(.421/extent.y,.327/extent.x,.327/extent.z);
  if(!Number.isFinite(scale)||scale<=0)throw Error('Expected a nonempty 3D mesh');
  const fit=new THREE.Matrix4().makeScale(scale,scale,scale);
  fit.setPosition(origin.clone().addScaledVector(center,-scale));
  contact.position.y=origin.y-.5*extent.y*scale-.0003;
  contact.scale.set(extent.x*scale/.32,extent.z*scale/.28,1);
  const batches=new Map();
  sculpt.traverse(child=>{
    if(!child.isMesh)return;
    const g=child.geometry;
    if(!g.attributes.normal)g.computeVertexNormals();
    const signature=child.material.uuid+Boolean(g.index)+Object.keys(g.attributes).sort().join(';');
    if(!batches.has(signature)){
      const original=child.material.clone();
      original.userData.paintMask=!!g.attributes._paint;
      original.userData.hasThroat=!!g.attributes._throat;
      batches.set(signature,{geoms:[],original});
    }
    batches.get(signature).geoms.push(g.clone().applyMatrix4(child.matrixWorld).applyMatrix4(fit));
  });
  for(const {geoms,original} of batches.values()){
    const geometry=geoms.length>1?mergeGeometries(geoms):geoms[0];
    const mesh=new THREE.Mesh(geometry,original);
    collection.push({mesh,original});scene.add(mesh);
  }
  batches.clear();
  relight();
  let prev=performance.now();
  function draw(ts){
    const dt=Math.min((ts-prev)*.001,.08);prev=ts;
    if(!document.hidden)orbit.update(dt);
    if(dirty){
      renderer.render(scene,camera);
      const str=Math.round(camera.zoom*100)+'%';
      if($('zoom').textContent!==str)$('zoom').textContent=str;
      dirty=false;
    }
    requestAnimationFrame(draw);
  }
  draw(prev);
  $('load').hidden=true;
}
start().catch(error=>{
  console.error(error);
  $('load').textContent='3Dの表示には WebGL 2 に対応した新しいブラウザをお使いください。';
  $('load').classList.add('error');
});
