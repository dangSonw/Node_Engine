// Emitted only for projects that override a dynamically rendered control.
(() => {
  if (globalThis.neSetContentRules) return;
  let observer, originals=new Map();
  function textNode(el) {
    const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
    while(walker.nextNode()) {
      const n=walker.currentNode;
      if(n.data.trim() && !n.parentElement.closest('svg,script,style')) return n;
    }
    return null;
  }
  function property(el,key) {
    if(key!=='text') return [el,key];
    if(el.matches('input[type=submit],input[type=button]')) return [el,'value'];
    let n=textNode(el);
    if(!n){n=document.createTextNode('');el.append(n);}
    return [n,'data'];
  }
  const read=(el,key)=>key==='data'?el.data:el.getAttribute(key);
  function write(el,key,value) {
    if(key==='data') el.data=value??'';
    else if(value===null)el.removeAttribute(key);
    else el.setAttribute(key,value);
  }
  globalThis.neSetContentRules=rules=>{
    observer?.disconnect();
    for(const [node,props] of originals) for(const [key,entry] of props)
      if(node.isConnected && read(node,key)===entry.value)write(node,key,entry.original);
    originals.clear();
    if(!rules.length)return;
    function update() {
      observer.disconnect();
      const wanted=new Map();
      for(const [selector,prop,value] of rules) for(const el of document.querySelectorAll(selector)){
        const [node,key]=property(el,prop);
        if(!wanted.has(node))wanted.set(node,new Map());
        wanted.get(node).set(key,value);
      }
      for(const [node,props] of originals) {
        if(!node.isConnected){originals.delete(node);continue;}
        for(const [key,entry] of props) if(!wanted.get(node)?.has(key)){
          if(read(node,key)===entry.value)write(node,key,entry.original);
          props.delete(key);
        }
        if(!props.size)originals.delete(node);
      }
      for(const [node,props] of wanted) for(const [key,value] of props){
        const current=read(node,key);
        if(current===value)continue;
        if(!originals.has(node))originals.set(node,new Map());
        const existing=originals.get(node).get(key);
        const original=existing && existing.value===current ? existing.original : current;
        originals.get(node).set(key,{original,value});
        write(node,key,value);
      }
      observer.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,
        attributeFilter:['id','name','type','title','value','placeholder','data-action','data-value','data-ne-id']});
    }
    observer=new MutationObserver(update);
    update();
  };
})();
