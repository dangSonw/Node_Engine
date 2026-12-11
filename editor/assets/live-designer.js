// Injected only into the editor's isolated JavaScript world.
(() => {
  if (globalThis.neInspect) return;
  let active = false, outline, picked, drag, consumed=false;
  const token = /^[A-Za-z0-9_-]{1,80}$/;
  const cssId = /^[A-Za-z_][A-Za-z0-9_-]{0,79}$/;
  function selector(el) {
    if (el.dataset.neId && token.test(el.dataset.neId)) return '[data-ne-id="'+el.dataset.neId+'"]';
    if (cssId.test(el.id)) return '#'+el.id;
    const form=el.closest('form[id]');
    if (form && cssId.test(form.id) && el.name && token.test(el.name))
      return '#'+form.id+' [name="'+el.name+'"]';
    if (form && cssId.test(form.id) && el.getAttribute('type')==='submit')
      return '#'+form.id+' [type="submit"]';
    if (!el.dataset.action || !token.test(el.dataset.action)) return '';
    const container=el.parentElement?.closest('[id]');
    let s=(container && cssId.test(container.id)?'#'+container.id+' ':'')+'[data-action="'+el.dataset.action+'"]';
    if (el.dataset.value && token.test(el.dataset.value)) s+='[data-value="'+el.dataset.value+'"]';
    return s;
  }
  function draw(el) {
    if (!outline) {
      outline=document.createElement('div');
      outline.style.cssText='position:fixed;pointer-events:none;border:2px solid #7652ed;box-sizing:border-box;z-index:2147483647';
      document.body.append(outline);
    }
    const b=el.getBoundingClientRect();
    Object.assign(outline.style,{top:b.y+'px',left:b.x+'px',width:b.width+'px',height:b.height+'px'});
  }
  function pick(event) {
    if (!active) return;
    event.preventDefault();event.stopImmediatePropagation();
    let el=event.target;
    while(el && !selector(el)) el=el.parentElement;
    if(consumed){consumed=false;return;}
    const props={};
    if(el){
      picked=selector(el);
      draw(el);
      const styles=getComputedStyle(el);
      props.text=el.innerText||'';
      props.placeholder=el.getAttribute('placeholder')||'';
      props.title=el.getAttribute('title')||'';
      for(const key of ['margin-top','margin-left','margin-right','margin-bottom','left','top','padding','width','height','gap','border-radius','font-size','color','background-color','opacity','display'])
        props[key]=styles.getPropertyValue(key);
    }else{
      picked='';
      outline?.remove();outline=null;
    }
    console.info('NE_PICK '+JSON.stringify({selector:picked,tag:el?.tagName||'',matches:picked?document.querySelectorAll(picked).length:0,
      name:(el?.getAttribute('aria-label')||el?.innerText||el?.tagName||'Point').slice(0,100),props,width:innerWidth,height:innerHeight,
      x:Math.round(event.clientX),y:Math.round(event.clientY)}));
  }
  function suppress(event){if(active){event.preventDefault();event.stopImmediatePropagation();}}
  document.addEventListener('click',pick,true);
  document.addEventListener('pointerdown',ev=>{
    if(!active||!ev.altKey||ev.button!==0)return;
    let el=ev.target;
    while(el&&!selector(el))el=el.parentElement;
    if(!el)return;
    const style=getComputedStyle(el),absolute=['absolute','fixed'].includes(style.position);
    const xProp=absolute?'left':'margin-left',yProp=absolute?'top':'margin-top';
    drag={el,key:selector(el),xProp,yProp,x:ev.clientX,y:ev.clientY,
      left:parseFloat(style[xProp])||0,top:parseFloat(style[yProp])||0};
    draw(el);
  },true);
  document.addEventListener('pointermove',ev=>{
    if(drag&&active)outline.style.transform='translate('+(ev.clientX-drag.x)+'px,'+(ev.clientY-drag.y)+'px)';
  },true);
  document.addEventListener('pointerup',ev=>{
    if(!drag)return;
    const d=drag;drag=null;outline.style.transform='';
    const dx=ev.clientX-d.x,dy=ev.clientY-d.y;
    if(!active||Math.abs(dx)+Math.abs(dy)<3)return;
    consumed=true;
    console.info('NE_DRAG '+JSON.stringify({selector:d.key,styles:{[d.xProp]:Math.round(d.left+dx)+'px',[d.yProp]:Math.round(d.top+dy)+'px'}}));
  },true);
  document.addEventListener('pointercancel',()=>{drag=null;if(outline)outline.style.transform='';},true);
  for(const kind of ['pointerdown','pointerup','mousedown','mouseup','dblclick'])document.addEventListener(kind,suppress,true);
  const refresh=()=>{const el=picked&&document.querySelector(picked);if(active&&el)draw(el);else outline?.remove();if(!outline?.isConnected)outline=null;};
  globalThis.neRefresh=refresh;
  globalThis.neReselect=key=>{
    picked=key && document.querySelector(key)?key:'';
    refresh();
    return Boolean(picked);
  };
  globalThis.neControls=()=>JSON.stringify(Array.from(document.querySelectorAll('button,input,select,textarea,form,[data-ne-id]'))
    .filter(el=>el.getClientRects().length).slice(0,256).map(el=>({selector:selector(el),tag:el.tagName,
      label:(el.getAttribute('aria-label')||el.labels?.[0]?.innerText||el.innerText||el.name||'').slice(0,128)})));
  globalThis.neInput=(key,value)=>{
    const matches=document.querySelectorAll(key),el=matches[0];
    if(active||matches.length!==1||!el.getClientRects().length||el.disabled||el.closest('[inert]'))return false;
    if(value===null){el.click();return true;}
    if(!['INPUT','SELECT','TEXTAREA'].includes(el.tagName)||el.type==='file')return false;
    el.value=value;el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));return true;
  };
  globalThis.neInspect = enabled => {
    if(active===enabled)return;
    active=enabled;
    if(!active){drag=null;consumed=false;}
    if(active){addEventListener('resize',refresh);document.addEventListener('scroll',refresh,true);}
    else {removeEventListener('resize',refresh);document.removeEventListener('scroll',refresh,true);}
    refresh();
  };
})();
