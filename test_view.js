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
      addEventListener(name, fn) {this[name] = fn}};
  }
  function element(id) {
    if (!elements.has(id)) elements.set(id, Object.assign(node(), {value: id === 'sort' ? 'name' : ''}));
    return elements.get(id);
  }
  function storage(map) {
    return {getItem: key => map.get(key) ?? null, setItem: (key, value) => map.set(key, value), removeItem: key => map.delete(key)};
  }
  const window = {scrollY: 0, history: {scrollRestoration: 'auto'},
    addEventListener(name, fn) {events[name] = fn},
    scrollTo(x, y) {this.scrollY = Math.min(y, element('list').children.length * 30)}};
  const context = vm.createContext({
    window, document: {getElementById: element, createElement: node, addEventListener() {}},
    sessionStorage: storage(session), localStorage: storage(local),
    setInterval() {}, setTimeout() {}, clearTimeout() {},
    fetch: async url => {
      requests.push(url);
      if (url.startsWith('/api/search?') && options.searchGate) await options.searchGate;
      if (url === '/api/favorites' && options.favoriteGate) await options.favoriteGate;
      return {ok: true, json: async () => url === '/api/health' ? {mode: 'filesystem'} : {items}};
    }
  });
  vm.runInContext(script, context);
  const run = code => vm.runInContext(code, context);
  const view = () => JSON.parse(session.get('efm.view'));
  const scroll = y => {window.scrollTo(0, y);events.scroll()};
  return {session, local, window, events, requests, element, run, view, scroll};
}
(async () => {
  const first = boot();
  await flush();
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
  console.log('View UI: default favorites, refresh directory/search/favorites, pending requests, sort, draft and scroll passed.');
})().catch(error => {console.error(error);process.exitCode = 1});
