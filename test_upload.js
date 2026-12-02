const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const script = fs.readFileSync('index.html', 'utf8').split('<script>')[1].split('</script>')[0];
const flush = () => new Promise(resolve => setImmediate(resolve));

async function scenario(responses) {
  const elements = new Map(), requests = [], timers = new Map();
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
    window: {addEventListener() {}, scrollTo() {}}, localStorage: {getItem() {}, removeItem() {}},
    navigator: {clipboard: {writeText: async value => { context.copied = value; }}},
    setInterval() {}, setTimeout(fn, ms) { timers.set(++nextTimer, {fn, ms}); return nextTimer; },
    clearTimeout(id) { timers.delete(id); },
    fetch: async (url, opts) => {
      let status = 200, body = {items: []};
      if (url.startsWith('/api/upload?')) {
        requests.push({url, body: opts.body});
        [status, body] = responses.shift();
      }
      return {ok: status < 400, status, json: async () => body};
    }
  });
  vm.runInContext(script, context);
  await flush();
  await vm.runInContext("browse('C/Downloads')", context);
  const file = {name: 'photo.jpg'};
  element('file').files = [file];
  const pending = element('file').onchange();
  await flush();
  return {element, requests, timers, pending, file, context};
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
  console.log('Upload UI: success, automatic dismissal, rename retry, repeated conflict, cancellation, and failure passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
