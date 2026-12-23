const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const script = fs.readFileSync('index.html', 'utf8').split('<script>')[1].split('</script>')[0];
const flush = () => new Promise(resolve => setImmediate(resolve));
const items = Array.from({length: 100}, (_, i) => ({name: 'item'+i, path: 'C/Docs/item'+i, modified: i}));
function boot(session = new Map(), local = new Map(), options = {}) {
  const elements = new Map(), events = {}, requests = [], timers = new Map();
  let timerId=0;
  function node() {
    return {value: '', children: [], setAttribute() {}, append(...children) {this.children.push(...children)},
      replaceChildren() {this.children = []}, querySelector() {return this}, focus() {}, setSelectionRange() {},
      addEventListener(name, fn) {this[name==='close'?'onclose':name] = fn}, showModal() {this.open=true}, close() {this.open=false;this.onclose?.()}};
  }
  function element(id) {
    if (!elements.has(id)) elements.set(id, Object.assign(node(), {value: id === 'sort' ? 'name' : ''}));
    return elements.get(id);
  }
  function storage(map) {
    return {getItem: key => map.get(key) ?? null, setItem: (key, value) => map.set(key, value), removeItem: key => map.delete(key)};
  }
  const trail = options.trail || {entries: [null], index: 0};
  const history = {scrollRestoration: 'auto',
    get state() {return trail.entries[trail.index]},
    replaceState(s) {trail.entries[trail.index] = structuredClone(s)},
    pushState(s) {trail.entries.splice(++trail.index, Infinity, structuredClone(s))},
    back() {if (trail.index>0) {trail.index--;events.popstate({state:this.state})}},
    forward() {if (trail.index<trail.entries.length-1) {trail.index++;events.popstate({state:this.state})}}
  };
  const window = {scrollY: 0, history,
    addEventListener(name, fn) {events[name] = fn},
    scrollTo(x, y) {this.scrollY = Math.min(y, element('list').children.length * 30)}};
  if(options.native)window.EFMNative=options.native;
  const context = vm.createContext({
    window, URLSearchParams, AbortController, File, Blob, navigator:options.navigator, location: {href:'',pathname:options.prefix||'/',search:options.search||''}, document: {getElementById: element, createElement: node, addEventListener() {}},
    loadShared:async id=>options.shared?.get(id),saveShared:async(id,files)=>options.shared?.set(id,files),removeShared:async id=>options.shared?.delete(id),
    sessionStorage: storage(session), localStorage: storage(local),
    setInterval() {}, setTimeout(fn,ms) {const id=++timerId;timers.set(id,{fn,ms});return id}, clearTimeout(id) {timers.delete(id)},
    fetch: async (url, opts) => {
      requests.push(url);
      if (options.prefix) {assert.ok(url.startsWith(options.prefix));url='/'+url.slice(options.prefix.length)}
      if (url.startsWith('/api/upload?') && options.uploads) {options.uploads.push({url,body:opts.body});return {ok:true,json:async()=>({})}}
      if (url.startsWith('/api/download?') && options.download) return {ok:true,blob:async()=>options.download};
      if (url.startsWith('/api/details') && options.details) return options.details(url,opts);
      if (url.startsWith('/api/archive') && options.archives) return {ok:true,json:async()=>options.archives(url,opts)};
      if (url.startsWith('/api/search?') && options.searchGate) await options.searchGate;
      if (url === '/api/favorites' && options.favoriteGate) await options.favoriteGate;
      if (options.missing && url.startsWith('/api/list?path='+encodeURIComponent(options.missing)+'&')) return {ok:false,status:404,json:async()=>({error:'File or directory not found'})};
      return {ok: true, json: async () => url === '/api/health' ? {mode: 'filesystem',desktop:'C/Users/Test/Desktop'} : {items}};
    }
  });
  vm.runInContext(script, context);
  const run = code => vm.runInContext(code, context);
  const view = () => JSON.parse(session.get('efm.view'));
  const scroll = y => {window.scrollTo(0, y);events.scroll()};
  return {session, local, window, events, requests, element, run, view, scroll, trail, timers};
}
(async () => {
  const details = boot(new Map(),new Map(),{prefix:'/efm/',details:async url=>({ok:true,json:async()=>url.includes('/preview?')?{text:'<script>text</script>',truncated:false}:{item:{name:'item0',path:'C/Docs/item0',size:42,type:'txt',preview:'text',modified:10,created:5}}})});
  await flush();
  details.scroll(300);
  const before=details.view();
  await details.element('list').children[0].children[0].onclick();
  await flush();
  assert.equal(details.element('details-dialog').open,true);
  assert.equal(details.element('details-name').textContent,'item0');
  assert.ok(details.requests.includes('/efm/api/details?path=C%2FDocs%2Fitem0'));
  await details.run('showDetailPreview(detailState)');
  assert.equal(details.element('details-preview-content').children[0].textContent,'<script>text</script>');
  details.element('details-close').onclick();
  assert.equal(details.element('details-dialog').open,false);
  assert.deepEqual(details.view(),before);
  assert.equal(details.window.scrollY,300);
  const selection = boot();
  await flush();
  const info=selection.element('list').children[0].children[0];
  info.onpointerdown({button:0,clientX:0,clientY:0});
  info.onpointermove({clientX:20,clientY:0});
  assert.equal([...selection.timers.values()].filter(t=>t.ms===500).length,0);
  info.onpointerdown({button:0,clientX:0,clientY:0});
  const long=[...selection.timers.values()].find(t=>t.ms===500);
  assert.ok(long);long.fn();
  assert.equal(selection.run('multiMode'),true);
  assert.equal(selection.run('selectedItems.size'),1);
  selection.element('list').children[0].children[1].onclick();
  assert.equal(selection.run('selectedItems.size'),1);
  selection.element('list').children[1].children[1].onpointerdown({button:0,clientX:0,clientY:0});
  selection.element('list').children[1].children[1].onclick();
  assert.equal(selection.run('selectedItems.size'),2);
  await selection.run("browse('C/Other')");
  assert.equal(selection.run('selectedItems.size'),2);
  selection.element('selection-exit').onclick();
  assert.equal(selection.run('selectedItems.size'),0);
  let registered;
  const prefix='/efm/', mounted=boot(new Map(),new Map(),{prefix,navigator:{serviceWorker:{register:async(url,opts)=>{registered=[url,opts.scope]}}}});
  await flush();
  assert.deepEqual(registered,['/efm/sw.js','/efm/']);
  await mounted.run("browse('C/Docs')");
  assert.ok(mounted.requests.includes('/efm/api/list?path=C%2FDocs&sort=name&order=asc'));
  mounted.run("download({name:'a.txt',path:'C/Docs/a.txt'})");
  assert.equal(mounted.run('location.href'),'/efm/api/download?path=C%2FDocs%2Fa.txt');
  mounted.run("archiveDownload({id:'123'})");
  assert.equal(mounted.run('location.href'),'/efm/api/archive/download?id=123');
  const oldLocal = new Map([['efm.favorites', JSON.stringify([{name:'old',path:'C/old'}])]]);
  const serverOnly = boot(new Map(), oldLocal);
  await flush();
  assert.equal(serverOnly.requests.filter(url=>url==='/api/favorites').length,1);
  assert.equal(serverOnly.run("isFavorite({path:'C/old'})"),false);
  assert.equal(serverOnly.element('list').children.length,100);
  const first = boot();
  await flush();
  let prompted = false;
  first.events.beforeinstallprompt({preventDefault(){}, prompt(){prompted=true;return Promise.resolve()},userChoice:Promise.resolve({outcome:'accepted'})});
  assert.equal(first.element('install-app').hidden,false);
  await first.element('install-app').onclick();
  assert.equal(prompted,true);
  assert.equal(first.element('install-app').hidden,true);
  first.events.appinstalled();
  assert.equal(first.element('install-app').hidden,true);
  assert.equal(first.view().mode, 'favorites');
  assert.equal(first.element('list').children.length, 100);
  assert.equal(first.window.history.scrollRestoration, 'manual');
  first.scroll(500);
  let releaseFavorites;
  const favoriteGate = new Promise(resolve => {releaseFavorites = resolve});
  const favoriteReload = boot(first.session, first.local, {favoriteGate});
  await flush();
  favoriteReload.events.pagehide();
  assert.equal(favoriteReload.view().scroll, 500);
  releaseFavorites();
  await flush();
  assert.equal(favoriteReload.window.scrollY, 500);
  favoriteReload.run("applyFavorites([...favorites].slice(1))");
  assert.equal(favoriteReload.window.scrollY, 500);
  await favoriteReload.run("browse('C/Docs')");
  favoriteReload.scroll(720);
  favoriteReload.element('q').value = 'draft';
  favoriteReload.element('q').input();
  const dirReload = boot(first.session, first.local);
  await flush();
  assert.equal(dirReload.view().mode, 'list');
  assert.equal(dirReload.view().path, 'C/Docs');
  assert.equal(dirReload.element('q').value, 'draft');
  assert.equal(dirReload.window.scrollY, 720);
  dirReload.element('q').value = 'ext:txt';
  await dirReload.run("runSearch('ext:txt')");
  dirReload.element('sort').value = 'modified';
  dirReload.element('order').onclick();
  await flush();
  dirReload.scroll(990);
  dirReload.element('q').value = 'unsubmitted';
  dirReload.element('q').input();
  let releaseSearch;
  const searchGate = new Promise(resolve => {releaseSearch = resolve});
  const searchReload = boot(first.session, first.local, {searchGate});
  await flush();
  searchReload.events.pagehide();
  assert.equal(searchReload.view().scroll, 990);
  releaseSearch();
  await flush();
  assert.equal(searchReload.window.scrollY, 990);
  assert.equal(searchReload.view().query, 'ext:txt');
  assert.equal(searchReload.element('q').value, 'unsubmitted');
  assert.ok(searchReload.requests.includes('/api/search?q=ext%3Atxt&sort=modified&order=desc'));
  await searchReload.run("browse('')");
  assert.equal(searchReload.window.scrollY, 0);
  const newTab = boot(new Map(), first.local);
  await flush();
  assert.equal(newTab.view().mode, 'list');
  assert.equal(newTab.view().path, 'C/Docs');
  assert.equal(newTab.element('desktop').hidden,false);
  await newTab.element('desktop').onclick();
  assert.equal(newTab.view().path,'C/Users/Test/Desktop');
  assert.equal(first.local.get('efm.lastDirectory'),'C/Users/Test/Desktop');
  const missing = boot(new Map(), first.local, {missing:'C/Users/Test/Desktop'});
  await flush();
  assert.equal(missing.view().mode,'favorites');
  assert.equal(first.local.has('efm.lastDirectory'),false);
  const received = new File(['abc'],'a.txt',{type:'text/plain'}), other = new File(['def'],'b.txt',{type:'text/plain'});
  const shared = new Map([['batch',[received,other]]]), uploads=[];
  const shareLocal=new Map([['efm.lastDirectory','C/Docs']]);
  const incoming=boot(new Map(),shareLocal,{search:'?share=batch',shared,uploads});
  await flush();
  assert.equal(incoming.view().path,'C/Docs');
  assert.equal(incoming.element('shared-panel').hidden,false);
  assert.equal(incoming.element('shared-upload').textContent,'选择上传目录');
  assert.equal(incoming.element('shared-upload').disabled,false);
  assert.equal(uploads.length,0);
  await incoming.run("runSearch('ext:txt')");
  assert.equal(incoming.element('shared-upload').disabled,false);
  await incoming.element('shared-desktop').onclick();
  assert.deepEqual(uploads.map(x=>x.body),[received,other]);
  assert.ok(uploads.every(x=>new URL(x.url,'http://localhost').searchParams.get('parent')==='C/Users/Test/Desktop'));
  assert.equal(shared.has('batch'),false);
  assert.equal(incoming.element('shared-panel').hidden,true);
  shared.set('choose',[received]);
  const chosen=boot(new Map(),shareLocal,{search:'?share=choose',shared,uploads});
  await flush();
  await chosen.element('shared-upload').onclick();
  assert.equal(chosen.element('shared-upload').textContent,'上传到此目录');
  assert.equal(uploads.length,2);
  await chosen.run("runSearch('ext:txt')");
  assert.equal(chosen.element('shared-upload').disabled,true);
  await chosen.run("browse('C/Other')");
  assert.equal(chosen.element('shared-upload').disabled,false);
  await chosen.element('shared-upload').onclick();
  assert.equal(new URL(uploads[2].url,'http://localhost').searchParams.get('parent'),'C/Other');
  assert.equal(shared.has('choose'),false);
  shared.set('discard',[other]);
  const discarded=boot(new Map(),shareLocal,{search:'?share=discard',shared,uploads});
  await flush();
  await discarded.element('shared-discard').onclick();
  assert.equal(shared.has('discard'),false);
  assert.equal(discarded.element('shared-panel').hidden,true);
  assert.equal(uploads.length,3);
  let sent;
  const outgoing=boot(new Map(),new Map(),{navigator:{canShare:({files})=>files[0].type==='text/plain',share:async data=>{sent=data}},download:new Blob(['abc'],{type:'text/plain'})});
  await flush();
  await outgoing.run("prepareShare('a.txt','/api/download?path=C/a.txt',3)");
  assert.equal(outgoing.element('share-send').disabled,false);
  await outgoing.element('share-send').onclick();
  assert.equal(sent.files[0].name,'a.txt');
  assert.equal(await sent.files[0].text(),'abc');
  assert.equal(outgoing.element('share-dialog').open,false);
  const queue=[{nativeId:'file-1',name:'video.avi',size:3},{nativeId:'file-2',name:'table.xlsx',size:4}],nativeRequests=[];
  let renamed=false;
  const bridge={postMessage(raw){
    const req=JSON.parse(raw);nativeRequests.push(req);
    const reply=x=>queueMicrotask(()=>this.onmessage({data:JSON.stringify({id:req.id,...x})}));
    if(req.op==='hello')reply({ok:true,result:{version:1,files:queue.slice(),importing:false}});
    else if(req.op==='list')reply({ok:true,result:queue.slice()});
    else if(req.op==='upload'&&!renamed){renamed=true;reply({ok:false,error:'Already exists; no overwrite',status:409})}
    else if(req.op==='remove'){queue.splice(queue.findIndex(f=>f.nativeId===req.fileId),1);reply({ok:true,result:true})}
    else {reply({progress:true,done:3,total:3});reply({ok:true,result:true})}
  }};
  const native=boot(new Map(),new Map([['efm.lastDirectory','C/Docs']]),{native:bridge,prefix:'/efm/'});
  await flush();assert.equal(native.view().path,'C/Docs');
  assert.equal(native.element('shared-panel').hidden,false);
  const uploadingNative=native.element('shared-desktop').onclick();
  await flush();assert.equal(native.element('rename').open,true);
  native.element('rename-name').value='video2.avi';
  native.element('rename').returnValue='retry';
  native.element('rename').close();
  await uploadingNative;
  assert.equal(queue.length,0);
  assert.ok(nativeRequests.some(x=>x.op==='upload'&&x.url.includes('video2.avi')));
  assert.ok(nativeRequests.filter(x=>x.op==='upload').every(x=>new URL(x.url,'http://localhost').searchParams.get('parent')==='C/Users/Test/Desktop'));
  await native.run("prepareShare('a.avi','/api/download?path=C/a.avi',3)");
  assert.ok(nativeRequests.some(x=>x.op==='share'&&x.name==='a.avi'&&x.url.startsWith('/efm/')));
  await native.run("download({name:'a.xlsx',path:'C/a.xlsx',size:3})");
  assert.ok(nativeRequests.some(x=>x.op==='download'&&x.name==='a.xlsx'));
  assert.equal(native.element('share-dialog').open,false);
  queue.push({nativeId:'cancel-1',name:'large.bin',size:100},{nativeId:'cancel-2',name:'next.bin',size:10});
  queue.push({nativeId:'cancel-3',name:'third.bin',size:100},{nativeId:'cancel-4',name:'queued.bin',size:100});
  const activeUploads=new Set();
  bridge.postMessage=function(raw){
    const req=JSON.parse(raw);nativeRequests.push(req);
    const reply=(id,x)=>queueMicrotask(()=>this.onmessage({data:JSON.stringify({id,...x})}));
    if(req.op==='upload'){activeUploads.add(req.id);reply(req.id,{progress:true,done:5120,total:102400})}
    else if(req.op==='cancel'){assert.ok(activeUploads.delete(req.task));reply(req.id,{ok:true,result:true});reply(req.task,{ok:false,error:'cancelled'})}
    else if(req.op==='list')reply(req.id,{ok:true,result:queue.slice()});
    else throw Error('unexpected '+req.op);
  };
  await native.run('refreshNativeQueue()');
  const beforeCancel=nativeRequests.length;
  const cancelledNative=native.element('shared-desktop').onclick();
  await flush();
  assert.equal(native.element('upload-bar').value,0);
  assert.equal(activeUploads.size,3);
  assert.match(native.element('upload-message').textContent,/large.bin · 5.*\nnext.bin · 5.*\nthird.bin · 5/);
  native.element('upload-cancel').onclick();
  await cancelledNative;
  assert.deepEqual(nativeRequests.slice(beforeCancel).map(x=>x.op),['upload','upload','upload','cancel','cancel','cancel']);
  assert.equal(activeUploads.size,0);
  assert.equal(queue.length,4);
  assert.equal(native.element('upload-panel').hidden,true);
  const nav = boot();
  await flush();
  assert.equal(nav.element('back').disabled,true);
  assert.equal(nav.element('forward').disabled,true);
  nav.scroll(300);
  await nav.run("browse('C/Docs')");
  nav.scroll(600);
  nav.element('q').value = 'ext:txt';
  nav.element('q').input();
  await nav.run("runSearch('ext:txt')");
  nav.scroll(900);
  assert.equal(nav.trail.entries.length,3);
  nav.element('back').onclick();
  await flush();
  assert.equal(nav.view().path,'C/Docs');
  assert.equal(nav.view().mode,'list');
  assert.equal(nav.window.scrollY,600);
  nav.element('back').onclick();
  await flush();
  assert.equal(nav.view().mode,'favorites');
  assert.equal(nav.window.scrollY,300);
  assert.equal(nav.element('back').disabled,true);
  nav.window.history.forward();
  await flush();
  nav.window.history.forward();
  await flush();
  assert.equal(nav.view().query,'ext:txt');
  assert.equal(nav.window.scrollY,900);
  assert.equal(nav.element('forward').disabled,true);
  nav.window.history.back();
  await flush();
  const reloaded = boot(nav.session, nav.local, {trail:nav.trail});
  await flush();
  assert.equal(reloaded.element('forward').disabled,false);
  assert.equal(reloaded.window.scrollY,600);
  reloaded.element('order').onclick();
  await flush();
  assert.equal(reloaded.trail.entries.length,3);
  await reloaded.run("browse('C/Docs')");
  assert.equal(reloaded.trail.entries.length,3);
  await reloaded.run("browse('C/Other')");
  assert.equal(reloaded.trail.entries.length,3);
  assert.equal(reloaded.element('forward').disabled,true);
  reloaded.window.history.back();
  await flush();
  assert.equal(reloaded.view().path,'C/Docs');
  let job = {id:'one',name:'Docs.zip',state:'scanning',total:0,done:0,files:0,completed_files:0,size:0};
  const archiveSession = new Map();
  const archives = (url,opts) => {
    if(url==='/api/archive/start'){
      assert.deepEqual(JSON.parse(opts.body),{paths:['C/Docs'],git_only:true});
      return {job};
    }
    return {jobs:[job]};
  };
  const packing = boot(archiveSession,new Map(),{archives});
  await flush();
  packing.run("openArchive({name:'Docs',path:'C/Docs'})");
  packing.element('archive-git').checked=true;
  await packing.element('archive-form').onsubmit({preventDefault(){}});
  await flush();
  assert.equal(packing.element('archive-dialog').open,false);
  job={...job,state:'packing',total:100,done:47,files:2,completed_files:1};
  await packing.run('pollArchives()');
  assert.equal(packing.element('archive-jobs').children[0].children[2].value,47);
  const resumed = boot(archiveSession,new Map(),{archives});
  await flush();
  job={...job,state:'ready',done:100,completed_files:2,size:65};
  await resumed.run('pollArchives()');
  assert.equal(resumed.run('location.href'),'');
  resumed.element('archive-jobs').children[0].children[1].onclick();
  assert.equal(resumed.run('location.href'),'/api/archive/download?id=one');
  resumed.run("location.href=''");
  await resumed.run('pollArchives()');
  assert.equal(resumed.run('location.href'),'');
  console.log('View UI: default favorites, refresh, back/forward, branch truncation, sort, draft and scroll passed.');
})().catch(error => {console.error(error);process.exitCode = 1});
