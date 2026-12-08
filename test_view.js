const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const script = fs.readFileSync('index.html', 'utf8').split('<script>')[1].split('</script>')[0];
const flush = () => new Promise(resolve => setImmediate(resolve));
const items = Array.from({length: 100}, (_, i) => ({name: 'item'+i, path: 'C/Docs/item'+i, modified: i}));
function boot(session = new Map(), local = new Map(), options = {}) {
  const elements = new Map(), events = {}, requests = [];
  function node() {
    return {value: '', children: [], setAttribute() {}, append(...children) {this.children.push(...children)},
      replaceChildren() {this.children = []}, querySelector() {return this},
      addEventListener(name, fn) {this[name] = fn}, showModal() {this.open=true}, close() {this.open=false}};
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
  const context = vm.createContext({
    window, location: {href:''}, document: {getElementById: element, createElement: node, addEventListener() {}},
    sessionStorage: storage(session), localStorage: storage(local),
    setInterval() {}, setTimeout() {}, clearTimeout() {},
    fetch: async (url, opts) => {
      requests.push(url);
      if (url.startsWith('/api/archive') && options.archives) return {ok:true,json:async()=>options.archives(url,opts)};
      if (url.startsWith('/api/search?') && options.searchGate) await options.searchGate;
      if (url === '/api/favorites' && options.favoriteGate) await options.favoriteGate;
      return {ok: true, json: async () => url === '/api/health' ? {mode: 'filesystem'} : {items}};
    }
  });
  vm.runInContext(script, context);
  const run = code => vm.runInContext(code, context);
  const view = () => JSON.parse(session.get('efm.view'));
  const scroll = y => {window.scrollTo(0, y);events.scroll()};
  return {session, local, window, events, requests, element, run, view, scroll, trail};
}
(async () => {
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
  assert.equal(newTab.view().mode, 'favorites');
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
      assert.deepEqual(JSON.parse(opts.body),{path:'C/Docs',git_only:true});
      return {job};
    }
    return {jobs:[job]};
  };
  const packing = boot(archiveSession,new Map(),{archives});
  await flush();
  packing.run("openArchive({name:'Docs',path:'C/Docs'})");
  packing.element('archive-git').checked=true;
  await packing.element('archive-form').onsubmit({preventDefault(){}});
  assert.equal(archiveSession.get('efm.archive.auto'),'one');
  job={...job,state:'packing',total:100,done:47,files:2,completed_files:1};
  await packing.run('pollArchives()');
  assert.equal(packing.element('archive-jobs').children[0].children[2].value,47);
  const resumed = boot(archiveSession,new Map(),{archives});
  await flush();
  job={...job,state:'ready',done:100,completed_files:2,size:65};
  await resumed.run('pollArchives()');
  assert.equal(resumed.run('location.href'),'/api/archive/download?id=one');
  assert.equal(archiveSession.has('efm.archive.auto'),false);
  resumed.run("location.href=''");
  await resumed.run('pollArchives()');
  assert.equal(resumed.run('location.href'),'');
  console.log('View UI: default favorites, refresh, back/forward, branch truncation, sort, draft and scroll passed.');
})().catch(error => {console.error(error);process.exitCode = 1});
