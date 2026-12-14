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
  // The buttons share the list's delegated handler. Clone their static markup
  // and set the imported label as text, including on the first render.
  const itemTemplate=document.createElement('li');
  itemTemplate.append(document.createTextNode(''));
  for(const name of ['Edit','Delete']){
    const button=document.createElement('button');
    button.type='button';
    button.textContent=name;
    button.dataset.recordAction=name.toLowerCase();
    itemTemplate.append(button);
  }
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
    let editing=null,pending=null,rows=[],draftVersion=0;
    field.addEventListener('input',()=>draftVersion++);
    const items=new Map();
    list.replaceChildren();
    list.addEventListener('click',event=>{
      const button=event.target.closest('button');
      if(!button)return;
      const id=button.parentElement.dataset.recordId;
      const row=rows.find(record=>record.id===id);
      if(!row)return;
      if(button.dataset.recordAction==='edit'){
        draftVersion++;
        editing=id;
        field.value=row.text;
        field.focus();
      }else if(button.dataset.recordAction==='delete'){
        confirm('Delete this item?',()=>transact({
          update:current=>current.filter(record=>record.id!==id),
          clearDraft:editing===id
        }));
      }
    });
    function createItem(row){
      const item=itemTemplate.cloneNode(true);
      item.dataset.recordId=row.id;
      item.firstChild.data=row.text+' ';
      items.set(row.id,item);
      return item;
    }
    function syncLabel(previous,row){
      if(previous.text!==row.text)items.get(row.id).firstChild.data=row.text+' ';
    }
    function reconcileRange(next,start,oldEnd,end,anchor){
      const positions=new Map();
      for(let i=start;i<end;i++)positions.set(next[i].id,i);

      // Keep the longest subsequence already in the requested order. Moving
      // one record down the list should not detach every button it passes.
      const tails=[],previous=[];
      for(let i=start;i<oldEnd;i++){
        const row=rows[i];
        const index=positions.get(row.id);
        if(index===undefined){
          items.get(row.id).remove();
          items.delete(row.id);
          continue;
        }
        syncLabel(row,next[index]);
        // tails[k] is the smallest possible final index of a run of k+1.
        let low=0,high=tails.length;
        while(low<high){
          const mid=Math.floor((low+high)/2);
          if(tails[mid]<index)low=mid+1;
          else high=mid;
        }
        previous[index]=low ? tails[low-1] : -1;
        tails[low]=index;
      }
      let keep=tails[tails.length-1];
      for(let i=end-1;i>=start;i--){
        const row=next[i];
        const item=items.get(row.id) || createItem(row);
        if(i===keep)keep=previous[i];
        else list.insertBefore(item,anchor);
        anchor=item;
      }
    }
    function draw(next){
      // Compare committed snapshots, since another tab can also write.
      // Only the range between matching IDs needs structural DOM changes.
      let start=0,oldEnd=rows.length,end=next.length;
      while(start<oldEnd && start<end && rows[start].id===next[start].id){
        syncLabel(rows[start],next[start]);
        start++;
      }
      while(oldEnd>start && end>start && rows[oldEnd-1].id===next[end-1].id){
        oldEnd--;
        end--;
        syncLabel(rows[oldEnd],next[end]);
      }
      if(start===oldEnd && start===end)return;
      const anchor=end<next.length ? items.get(next[end].id) : null;
      if(start===oldEnd){
        const batch=document.createDocumentFragment();
        for(let i=start;i<end;i++)batch.append(createItem(next[i]));
        list.insertBefore(batch,anchor);
        return;
      }
      reconcileRange(next,start,oldEnd,end,anchor);
    }
    function transact({update,replacement,clearDraft=true}={}){
      const saving=update || replacement;
      const submittedVersion=draftVersion;
      const txn=db.transaction('lists',saving?'readwrite':'readonly');
      const store=txn.objectStore('lists');
      let next=replacement,error;
      txn.oncomplete=()=>{
        draw(next);
        rows=next;
        msg.textContent=rows.length+' / '+maxCount;
        // IndexedDB commits asynchronously. A later edit owns the field now.
        if(saving && clearDraft && submittedVersion===draftVersion){
          editing=null;
          form.reset();
        }
      };
      txn.onabort=()=>msg.textContent=error||'Could not save the list.';
      function abort(reason){
        error=reason.message;
        txn.abort();
      }
      // A confirmed backup already contains a complete, validated snapshot.
      if(replacement){
        try{store.put(replacement,key);}catch(e){abort(e);}
        return;
      }
      const req=store.get(key);
      req.onsuccess=()=>{
        try{
          const current=req.result||[];
          next=update?update(current):current;
          if(next!==current){
            next=validate(next);
            store.put(next,key);
          }
        }catch(e){abort(e);}
      };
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
      transact({update(current){
        if(!id)return current.concat({id:crypto.randomUUID(),text});
        const row=current.find(record=>record.id===id);
        if(!row)throw Error('Item was removed.');
        // Compare with the transaction's snapshot, which can include other tabs' edits.
        if(row.text===text)return current;
        return current.map(record=>record===row?{id,text}:record);
      }});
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
        confirm('Replace this list with '+next.length+' items?',()=>transact({replacement:next}));
      }catch(error){msg.textContent=error.message;}
      finally{e.target.value='';}
    };
    transact();
  }
})();
