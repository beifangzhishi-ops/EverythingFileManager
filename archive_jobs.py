"""Server-side ZIP jobs, independent of browser navigation."""
import os
import stat
import subprocess
import threading
import time
import uuid
import zipfile
from pathlib import Path

TTL = 3600
CHUNK = 1024 * 1024


class ArchiveError(Exception):
    pass


class Cancelled(Exception):
    pass


def safe_stat(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ArchiveError(f'不支持链接或重解析点：{path}')
    return info


class ArchiveJobs:
    def __init__(self, cache):
        self.cache = Path(cache).resolve()
        self.lock = threading.RLock()
        self.jobs = {}

    def _update(self, job, **changes):
        with self.lock:
            job.update(changes)

    def _public(self, job):
        return {k: v for k, v in job.items() if k not in ('cancel', 'file')}

    def _expire(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job['state'] not in ('ready', 'failed', 'cancelled'):
                return
            try:
                job['file'].unlink(missing_ok=True)
            except OSError:
                self._schedule_expiry(job_id, 60)
                return
            self.jobs.pop(job_id, None)

    def _schedule_expiry(self, job_id, delay=TTL):
        timer = threading.Timer(delay, self._expire, args=(job_id,))
        timer.daemon = True
        timer.start()

    def list(self):
        with self.lock:
            return [self._public(j) for j in reversed(list(self.jobs.values()))]

    def start(self, sources, git_only=False):
        sources = list(dict.fromkeys(Path(p).resolve(strict=True) for p in sources))
        sources = [p for p in sources if not any(q != p and q in p.parents for q in sources)]
        if not sources or any(not p.name for p in sources):
            raise ArchiveError('请选择普通文件或文件夹')
        if git_only and (len(sources) != 1 or not sources[0].is_dir()):
            raise ArchiveError('Git 精简模式仅支持单个文件夹')
        if any(p == self.cache or self.cache in p.parents for p in sources):
            raise ArchiveError('不能打包临时归档目录')
        names, roots = set(), []
        for p in sources:
            name = p.name
            stem, suffix = (p.stem, p.suffix) if p.is_file() else (name, '')
            i = 1
            while name.casefold() in names:
                name = f'{stem} ({i}){suffix}'
                i += 1
            names.add(name.casefold())
            roots.append((p, name))
        with self.lock:
            if any(j['state'] in ('scanning', 'packing') for j in self.jobs.values()):
                raise ArchiveError('已有打包任务正在运行')
            self.cache.mkdir(parents=True, exist_ok=True)
            # Remove expired ZIPs left by a previous service instance.
            for old in self.cache.glob('*.zip'):
                try:
                    if time.time() - old.stat().st_mtime > TTL:
                        old.unlink()
                except OSError:
                    pass
            job_id = uuid.uuid4().hex
            job = dict(id=job_id, name=(sources[0].name if len(sources)==1 else '文件合集-' + time.strftime('%Y%m%d-%H%M%S')) + '.zip', state='scanning',
                       done=0, total=0, files=0, completed_files=0, current='',
                       size=0, error='', git_only=git_only,
                       cancel=threading.Event(), file=self.cache / (job_id + '.zip'))
            self.jobs[job_id] = job
            threading.Thread(target=self._run, args=(job, roots), daemon=True).start()
            return self._public(job)

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise KeyError(job_id)
            if job['state'] in ('scanning', 'packing'):
                job['cancel'].set()
            return self._public(job)

    def open_download(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job['state'] != 'ready':
                raise KeyError(job_id)
            return job['file'].open('rb'), job['name'], job['size']

    def _check(self, job):
        if job['cancel'].is_set():
            raise Cancelled()

    def _scan(self, job, source):
        files, dirs = [], {source}
        if job['git_only']:
            try:
                proc = subprocess.run(['git', '-C', str(source), 'ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', '.'],
                                      capture_output=True, check=True, timeout=120,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except (OSError, subprocess.SubprocessError) as exc:
                raise ArchiveError('Git 文件列表读取失败，请确认目录属于 Git 仓库') from exc
            for name in dict.fromkeys(proc.stdout.decode('utf-8').split('\0')):
                self._check(job)
                if not name:
                    continue
                rel = Path(name)
                if rel.is_absolute() or '..' in rel.parts or '.git' in rel.parts:
                    raise ArchiveError('Git 返回了无效项目路径')
                p = source / rel
                if p == self.cache or self.cache in p.parents:
                    continue
                # Validate all parent components, including tracked submodules.
                try:
                    cur = source
                    parents = []
                    for part in rel.parts[:-1]:
                        cur = cur / part
                        safe_stat(cur)
                        parents.append(cur)
                    info = safe_stat(p)
                except FileNotFoundError:
                    continue  # tracked file deleted in the current worktree
                if not stat.S_ISREG(info.st_mode):
                    raise ArchiveError(f'Git 精简模式仅支持普通文件：{p}')
                dirs.update(parents)
                files.append((p, info))
        else:
            pending = [source]
            while pending:
                self._check(job)
                folder = pending.pop()
                safe_stat(folder)
                for p in folder.iterdir():
                    self._check(job)
                    if p == self.cache:
                        continue
                    info = safe_stat(p)
                    if stat.S_ISDIR(info.st_mode):
                        dirs.add(p)
                        pending.append(p)
                    elif stat.S_ISREG(info.st_mode):
                        files.append((p, info))
                    else:
                        raise ArchiveError(f'不支持的文件类型：{p}')
        return files, sorted(dirs)

    def _run(self, job, roots):
        try:
            files, dirs = [], []
            for source, name in roots:
                self._check(job)
                st = safe_stat(source)
                if stat.S_ISDIR(st.st_mode):
                    f, d = self._scan(job, source)
                elif stat.S_ISREG(st.st_mode):
                    f, d = [(source, st)], []
                else:
                    raise ArchiveError(f'不支持的文件类型：{source}')
                def arc(p):
                    return name if p == source else name + '/' + p.relative_to(source).as_posix()
                files.extend((p, st, source, arc(p)) for p, st in f)
                dirs.extend((p, source, arc(p)) for p in d)
            self._check(job)
            self._update(job, state='packing', total=sum(s.st_size for _, s, _, _ in files), files=len(files))
            done = 0
            with zipfile.ZipFile(job['file'], 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as out:
                for folder, source, arcname in dirs:
                    self._check(job)
                    for parent in reversed(folder.parents):
                        if parent == source or source in parent.parents: safe_stat(parent)
                    safe_stat(folder)
                    out.write(folder, arcname + '/')
                for i, (p, before, source, arcname) in enumerate(files):
                    self._check(job)
                    self._update(job, current=arcname)
                    # Recheck the path after scanning; never intentionally follow links.
                    for parent in reversed(p.parents):
                        if parent == source or source in parent.parents:
                            safe_stat(parent)
                    now = safe_stat(p)
                    if (now.st_size, now.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
                        raise ArchiveError(f'文件在打包期间发生变化：{p.name}')
                    info = zipfile.ZipInfo.from_file(p, arcname, strict_timestamps=False)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info._compresslevel = 1
                    read = 0
                    with p.open('rb') as f, out.open(info, 'w', force_zip64=True) as dest:
                        while True:
                            self._check(job)
                            chunk = f.read(CHUNK)
                            if not chunk:
                                break
                            dest.write(chunk)
                            read += len(chunk)
                            done += len(chunk)
                            self._update(job, done=done)
                        after = os.fstat(f.fileno())
                    if read != before.st_size or after.st_mtime_ns != before.st_mtime_ns:
                        raise ArchiveError(f'文件在打包期间发生变化：{p.name}')
                    self._update(job, completed_files=i+1)
            with self.lock:
                self._check(job)
                self._update(job, state='ready', size=job['file'].stat().st_size, current='')
        except Cancelled:
            self._update(job, state='cancelled', current='')
        except Exception as exc:
            self._update(job, state='failed', error=str(exc), current='')
        finally:
            if job['state'] != 'ready':
                try:
                    job['file'].unlink(missing_ok=True)
                except OSError:
                    pass
            self._schedule_expiry(job['id'])
