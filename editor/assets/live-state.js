// This world is installed by the Designer before any application script runs.
(() => {
  const api=globalThis.NodeEnginePreview={};
  const fields='input,textarea,select';
  function key(el) {
    if(!el)return '';
    if(el.id)return '#'+CSS.escape(el.id);
    const parent=el.closest('form[id],[id]');
    if(el.name && parent)return '#'+CSS.escape(parent.id)+' [name='+CSS.escape(el.name)+']';
    return '';
  }
  function entries() {
    const counts=new Map();
    return Array.from(document.querySelectorAll(fields)).flatMap(el=>{
      if(['file','password'].includes(el.type))return [];
      const k=key(el);
      if(!k)return [];
      const index=counts.get(k)||0;counts.set(k,index+1);
      return [{el,k,index}];
    });
  }
  globalThis.neCaptureSession=()=>{
    const inputs=entries().map(({el,k,index})=>({k,index,value:el.value,checked:el.checked,
      options:el.multiple?Array.from(el.selectedOptions,o=>o.value):null}));
    const scroll=Array.from(document.querySelectorAll('[id]')).filter(e=>e.scrollTop||e.scrollLeft)
      .map(e=>[e.id,e.scrollLeft,e.scrollTop]);
    const active=document.activeElement;
    const s=JSON.stringify({custom:api.capture?.()??null,inputs,scroll,focus:key(active),
      selection:active?.selectionStart!=null?[active.selectionStart,active.selectionEnd]:null,
      position:[scrollX,scrollY]});
    if(s.length>524288)throw Error('Preview state exceeds 512 KiB');
    return s;
  };
  globalThis.neRestoreSession=async s=>{
    await api.ready;
    if(api.restore)await api.restore(s.custom);
    for(const row of s.inputs) {
      const el=document.querySelectorAll(row.k)[row.index];
      if(!el||!el.matches(fields)||['password','file'].includes(el.type))continue;
      if(el.multiple && row.options)for(const o of el.options)o.selected=row.options.includes(o.value);
      else if(el.type==='checkbox'||el.type==='radio')el.checked=row.checked;
      else el.value=row.value;
    }
    const active=s.focus&&document.querySelector(s.focus);
    if(active){active.focus({preventScroll:true});if(s.selection && active.setSelectionRange)active.setSelectionRange(...s.selection);}
    for(const [id,x,y] of s.scroll)document.getElementById(id)?.scrollTo(x,y);
    scrollTo(...s.position);
  };
})();
