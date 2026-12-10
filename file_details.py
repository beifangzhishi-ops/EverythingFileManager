"""On-demand metadata, bounded previews and directory scan events."""
import json
import os
import shutil
import stat
import subprocess
import time

TEXT = set('txt md log csv tsv json jsonl yaml yml xml ini cfg conf py js ts jsx tsx css html htm tex bib sh ps1 bat c cpp h hpp java rs go sql toml ipynb svg'.split())
IMAGES = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp', 'bmp': 'image/bmp', 'avif': 'image/avif'}
MEDIA = {'mp4': 'video/mp4', 'webm': 'video/webm', 'mov': 'video/quicktime', 'm4v': 'video/mp4', 'mp3': 'audio/mpeg', 'wav': 'audio/wav', 'ogg': 'audio/ogg', 'm4a': 'audio/mp4', 'flac': 'audio/flac', 'aac': 'audio/aac', 'mkv': 'video/x-matroska', 'avi': 'video/x-msvideo'}

def preview_kind(path):
    ext = path.suffix.lower().lstrip('.')
    if ext in TEXT: return 'text'
    if ext in IMAGES: return 'image'
    if ext in MEDIA: return MEDIA[ext].split('/')[0]
    if ext == 'pdf': return 'pdf'
    return None

def extra_metadata(path):
    kind = preview_kind(path)
    if kind == 'image':
        from PIL import Image
        with Image.open(path) as im:
            return {'width': im.width, 'height': im.height}
    if kind == 'pdf':
        import pymupdf as fitz
        with fitz.open(str(path)) as doc:
            return {'pages': doc.page_count}
    if kind in ('audio', 'video'):
        ffprobe = shutil.which('ffprobe')
        if not ffprobe: raise ValueError('ffprobe unavailable')
        result = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'format=duration,bit_rate:stream=codec_type,width,height,bit_rate', '-of', 'json', str(path)], capture_output=True, timeout=12, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode: raise ValueError('Cannot read media metadata')
        data = json.loads(result.stdout)
        fmt = data.get('format', {})
        out = {k: float(fmt[k]) for k in ('duration', 'bit_rate') if fmt.get(k) not in (None, 'N/A')}
        video = next((s for s in data.get('streams', []) if s.get('codec_type') == 'video' and kind == 'video'), {})
        out.update({k: video[k] for k in ('width', 'height') if k in video})
        return out
    return {}

def text_preview(path):
    with path.open('rb') as f: raw = f.read(128 * 1024 + 1)
    truncated = len(raw) > 128 * 1024
    raw = raw[:128 * 1024]
    for encoding in (('utf-16',) if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else ('utf-8-sig', 'gb18030')):
        try: return {'text': raw.decode(encoding), 'truncated': truncated}
        except UnicodeError: pass
    return {'text': raw.decode('utf-8', errors='replace'), 'truncated': truncated}

def pdf_page(path, page):
    import pymupdf as fitz
    with fitz.open(str(path)) as doc:
        if not 1 <= page <= doc.page_count: raise ValueError('Invalid page')
        p = doc[page - 1]
        scale = min(2, 1400 / max(p.rect.width, p.rect.height, 1))
        return p.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes('png')

def scan_directory(path):
    """Yield incremental totals; skip reparse points and inaccessible entries."""
    totals = dict(size=0, files=0, directories=0, skipped=0)
    last = time.monotonic()
    stack = [iter_directory(path)]
    yield dict(totals, done=False, current='')
    try:
        while stack:
            try: entry = next(stack[-1])
            except StopIteration:
                stack.pop()
                continue
            except OSError:
                totals['skipped'] += 1
                stack.pop()
                continue
            try:
                st = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 0x400:
                    totals['skipped'] += 1
                elif stat.S_ISDIR(st.st_mode):
                    totals['directories'] += 1
                    stack.append(iter_directory(entry.path))
                elif stat.S_ISREG(st.st_mode):
                    totals['files'] += 1
                    totals['size'] += st.st_size
            except OSError:
                totals['skipped'] += 1
            now = time.monotonic()
            if now - last >= .25:
                last = now
                yield dict(totals, done=False, current=str(entry.path))
        yield dict(totals, done=True, current='')
    finally:
        for it in stack: it.close()

def iter_directory(path):
    with os.scandir(path) as entries:
        yield from entries
