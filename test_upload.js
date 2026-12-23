const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const html = fs.readFileSync('index.html', 'utf8');
assert.match(html, /<input id="file" type="file" multiple>/);
const script = html.split('<script>')[1].split('</script>')[0];
const flush = () => new Promise(resolve => setImmediate(resolve));

async function scenario(responses, files = [{name: 'photo.jpg'}]) {
  const elements = new Map(), requests = [], timers = new Map(), lists = [];
  let nextTimer = 0;
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      value: id === 'sort' ? 'name' : '', textContent: '', files: [],
      setAttribute() {}, querySelector() { return this; }, replaceChildren() {},
      addEventListener(type, fn) { this[type] = fn; }, focus() {}, setSelectionRange() {},
      showModal() { this.open = true; },
      finish(value) { this.returnValue = value; this.open = false; this.close(); }
    });
    return elements.get(id);
  }
  const context = vm.createContext({
    document: {getElementById: element, addEventListener() {}},
    window: {history: {state: null, replaceState(s) {this.state=s}, pushState(s) {this.state=s}}, addEventListener() {}, scrollTo() {}}, localStorage: {getItem() {}, removeItem() {}},
    navigator: {clipboard: {writeText: async value => { context.copied = value; }}},
    setInterval() {}, setTimeout(fn, ms) { timers.set(++nextTimer, {fn, ms}); return nextTimer; },
    clearTimeout(id) { timers.delete(id); },
    AbortController,
    fetch: async (url, opts) => {
      let status = 200, body = {items: []};
      if (url.startsWith('/api/list?')) lists.push(url);
      if (url.startsWith('/api/upload?')) {
        requests.push({url, body: opts.body});
        const response = responses.shift();
        if(typeof response === 'function') await response(opts.signal);
        else [status, body] = response;
      }
      return {ok: status < 400, status, json: async () => body};
    }
  });
  vm.runInContext(script, context);
  await flush();
  await vm.runInContext("browse('C/Downloads')", context);
  const file = files[0];
  element('file').files = files;
  const pending = element('file').onchange();
  await flush();
  return {element, requests, timers, pending, file, context, lists};
}

(async () => {
  const success = await scenario([[201, {}]]);
  await success.pending;
  assert.equal(success.element('toast').textContent, '上传成功：photo.jpg');
  const timer = [...success.timers.values()][0];
  assert.equal(timer.ms, 2500);
  timer.fn();
  assert.equal(success.element('toast').textContent, '');
  await vm.runInContext("copyPath({absolute_path:'C:/Downloads/photo.jpg'})", success.context);
  assert.equal(success.context.copied, 'C:/Downloads/photo.jpg');
  assert.equal(success.element('toast').textContent, '已复制路径');
  assert.equal([...success.timers.values()].at(-1).ms, 2500);

  const conflict = [409, {error: 'Already exists; no overwrite'}];
  const retry = await scenario([conflict, conflict, [201, {}]]);
  assert.equal(retry.element('rename').open, true);
  assert.equal(retry.element('rename-name').value, 'photo (1).jpg');
  retry.element('rename').finish('retry');
  await flush();
  assert.equal(retry.element('rename-name').value, 'photo (2).jpg');
  retry.element('rename-name').value = 'new.jpg';
  retry.element('rename').finish('retry');
  await retry.pending;
  assert.deepEqual(retry.requests.map(x => new URL(x.url, 'http://localhost').searchParams.get('name')), ['photo.jpg', 'photo (1).jpg', 'new.jpg']);
  assert.ok(retry.requests.every(x => x.body === retry.file));
  assert.equal(retry.element('toast').textContent, '上传成功：new.jpg');

  const cancel = await scenario([conflict]);
  cancel.element('rename').finish('cancel');
  await cancel.pending;
  assert.equal(cancel.requests.length, 1);
  assert.match(cancel.element('status').textContent, /上传失败/);

  const failure = await scenario([[403, {error: 'Permission denied'}]]);
  await failure.pending;
  assert.equal(failure.element('toast').textContent, '上传失败：没有目标目录的写入权限');
  assert.equal(failure.element('toast').className, 'error');
  assert.equal(failure.element('rename').open, undefined);

  const files = ['a.txt', 'b.txt', 'c.txt', 'd.txt', 'e.txt'].map(name => ({name}));
  const batch = await scenario([[201, {}], conflict, conflict, [403, {error: 'Permission denied'}], [201, {}], conflict, [201, {}]], files);
  assert.equal(batch.element('rename').open, true);
  assert.equal(batch.element('rename-cancel').textContent, '跳过此文件');
  assert.equal(batch.element('upload').textContent, '上传中 3/5');
  assert.equal(batch.element('upload').disabled, true);
  assert.equal(batch.lists.length, 1);
  batch.element('rename').finish('retry');
  await flush();
  assert.equal(batch.element('rename-name').value, 'c (1).txt');
  batch.element('rename').finish('cancel');
  await flush();
  assert.equal(batch.element('rename-name').value, 'b (2).txt');
  batch.element('rename').finish('retry');
  await batch.pending;
  assert.deepEqual(batch.requests.map(x => new URL(x.url, 'http://localhost').searchParams.get('name')), ['a.txt', 'b.txt', 'c.txt', 'd.txt', 'e.txt', 'b (1).txt', 'b (2).txt']);
  assert.deepEqual(batch.requests.map(x => x.body), [files[0], files[1], files[2], files[3], files[4], files[1], files[1]]);
  assert.ok(batch.requests.every(x => new URL(x.url, 'http://localhost').searchParams.get('parent') === 'C/Downloads'));
  assert.equal(batch.lists.length, 2);
  assert.equal(batch.element('toast').textContent, '上传完成：成功 3，失败 1，跳过 1');
  assert.match(batch.element('status').textContent, /d\.txt：没有目标目录的写入权限/);
  assert.match(batch.element('status').textContent, /c\.txt：已跳过/);
  assert.equal(batch.element('upload').disabled, false);
  assert.equal(batch.element('file').value, '');

  const releases=[],aborted=[];
  const hold=signal=>new Promise((resolve,reject)=>{
    releases.push(resolve);
    signal.addEventListener('abort',()=>{aborted.push(signal);reject(new Error('aborted'))});
  });
  const interrupted=await scenario(files.map(()=>hold),files);
  assert.equal(interrupted.requests.length,3);
  releases[1]();
  await flush();
  assert.equal(interrupted.requests.length,4);
  assert.equal(interrupted.element('upload-message').textContent,'已处理 1/5\na.txt\nc.txt\nd.txt');
  assert.equal(interrupted.element('upload-panel').hidden,false);
  interrupted.element('upload-cancel').onclick();
  await interrupted.pending;
  assert.equal(interrupted.requests.length,4);
  assert.equal(aborted.length,3);
  assert.equal(interrupted.element('upload-panel').hidden,true);
  assert.equal(interrupted.element('toast').textContent,'已取消上传：成功 1，失败 0，跳过 0，未完成 4');
  assert.equal(interrupted.lists.length,2);
  const navigated = await scenario([conflict, [201, {}]], files.slice(0, 2));
  await vm.runInContext("browse('C/Other')", navigated.context);
  navigated.element('rename').finish('cancel');
  await navigated.pending;
  assert.equal(navigated.lists.length, 2);
  assert.ok(navigated.requests.every(x => new URL(x.url, 'http://localhost').searchParams.get('parent') === 'C/Downloads'));
  assert.equal(vm.runInContext('path', navigated.context), 'C/Other');
  console.log('Upload UI: single and batch success, automatic dismissal, rename retry, skip, failure continuation, destination stability and refresh passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
