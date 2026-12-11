// Optional portable widgets. Open a database only when the layout uses a list.
(() => {
  for (const box of document.querySelectorAll('[ne-pref]')) {
    const key = 'nodeengine.preference.' + box.getAttribute('ne-pref');
    try { const value=localStorage.getItem(key); if(value!==null)box.checked=value==='true'; } catch {}
    box.addEventListener('change',()=>{try{localStorage.setItem(key,String(box.checked));}catch{box.checked=!box.checked;}});
  }
  const lists=document.querySelectorAll('[ne-records]');
  if (!lists.length) return;
  const open=indexedDB.open('nodeengine.portable.records',1);
  open.onupgradeneeded=()=>open.result.createObjectStore('lists');
  open.onerror=()=>lists.forEach(el=>el.querySelector('[role=status]').textContent='Could not open local storage.');
  open.onsuccess=()=>{
    const db=open.result;
    db.onversionchange=()=>db.close();
    for(const section of lists) bind(section,db);
  };
  const maxCount=512, maxFile=512*1024;
  function validate(rows){
    if(!Array.isArray(rows)||rows.length>maxCount)throw Error('List limit is 512 items.');
    const seen=new Set();
    for(const r of rows){
      if(!r||typeof r.id!=='string'||!/^[\w-]{1,64}$/.test(r.id)||seen.has(r.id)||
         typeof r.text!=='string'||!r.text.trim()||r.text.length>120)throw Error('Invalid record.');
      seen.add(r.id);
    }
    return rows.map(({id,text})=>({id,text}));
  }
  function bind(section,db){
    const key=section.getAttribute('ne-records'), msg=section.querySelector('[role=status]');
    const form=section.querySelector('form'),field=form.querySelector('[type=text]'),list=section.querySelector('ul');
    const dialog=section.querySelector('dialog');
    let editing=null,pending=null,rows=[];
    function draw(){
      list.replaceChildren();
      for(const row of rows){
        const item=document.createElement('li');
        item.append(document.createTextNode(row.text+' '));
        for(const name of ['Edit','Delete']){
          const button=document.createElement('button');
          button.type='button';button.textContent=name;
          button.addEventListener('click',()=>{
            if(name==='Edit'){editing=row.id;field.value=row.text;field.focus();}
            else confirm('Delete this item?',()=>mutate(items=>items.filter(r=>r.id!==row.id)));
          });
          item.append(button);
        }
        list.append(item);
      }
    }
    function mutate(change){
      const txn=db.transaction('lists',change?'readwrite':'readonly'),store=txn.objectStore('lists');
      const req=store.get(key);
      let next,error;
      req.onsuccess=()=>{
        try{
          const current=req.result||[];
          next=change?validate(change(current)):current;
          if(change)store.put(next,key);
        }catch(e){error=e.message;txn.abort();}
      };
      txn.oncomplete=()=>{rows=next;draw();msg.textContent=rows.length+' / '+maxCount;
        if(change){editing=null;form.reset();}};
      txn.onabort=()=>msg.textContent=error||'Could not save the list.';
    }
    function confirm(text,action){
      dialog.querySelector('p').textContent=text;pending=action;dialog.showModal();
    }
    const [yes,no]=dialog.querySelectorAll('[type=button]');
    yes.onclick=()=>{const action=pending;dialog.close();pending=null;action?.();};
    no.onclick=()=>dialog.close();
    // A close event from the previous prompt can arrive after the next one opens.
    dialog.addEventListener('close',()=>{if(!dialog.open)pending=null;});
    form.onsubmit=e=>{
      e.preventDefault();
      const text=field.value.trim(),id=editing;
      if(!text)return;
      mutate(items=>{
        if(id && !items.some(r=>r.id===id))throw Error('Item was removed.');
        return id?items.map(r=>r.id===id?{id,text}:r):items.concat({id:crypto.randomUUID(),text});
      });
    };
    section.querySelector(':scope > [type=button]').onclick=()=>{
      const json=JSON.stringify({format:'NodeEngine.records',version:1,rows});
      if(window.NodeRecordFiles){window.NodeRecordFiles.save(json);return;}
      const url=URL.createObjectURL(new Blob([json],{type:'application/json'})),a=document.createElement('a');
      a.href=url;a.download='records.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    };
    section.querySelector('[type=file]').onchange=async e=>{
      try{
        const file=e.target.files[0];if(!file)return;
        if(file.size>maxFile)throw Error('Backup exceeds 512 KiB.');
        const data=JSON.parse(await file.text());
        if(data.format!=='NodeEngine.records'||data.version!==1)throw Error('Invalid backup.');
        const next=validate(data.rows);
        confirm('Replace this list with '+next.length+' items?',()=>mutate(()=>next));
      }catch(error){msg.textContent=error.message;}
      finally{e.target.value='';}
    };
    mutate(null);
  }
})();
