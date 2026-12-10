"""Bounded range downloads of immutable public fixtures, verified as whole files."""
import concurrent.futures
import hashlib
import re
import threading
import time
import urllib.request

CONNECTIONS = threading.Semaphore(8)
CHUNK = 8 * 1024 * 1024


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        while data := source.read(CHUNK):
            result.update(data)
    return result.hexdigest()


def download(record, target):
    assert record['url'].startswith('https://archive.org/download/')
    if target.exists() and digest(target) == record['sha256']:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix('.partial')
    request = urllib.request.Request(record['url'], headers={
        'Range': 'bytes=0-0', 'Accept-Encoding': 'identity',
    })
    with CONNECTIONS, urllib.request.urlopen(request, timeout=90) as response:
        match = re.fullmatch(r'bytes 0-0/(\d+)', response.headers.get('Content-Range', ''))
        total = int(match[1]) if response.status == 206 and match else None
        if total is not None:
            assert len(response.read(2)) == 1 and total > 0
    if total is not None and record.get('size') is not None:
        assert total == int(record['size']), 'Original fixture size changed'
    if total is None:
        # Some public mirrors do not support ranges. Preserve ordinary HTTP
        # transfer and the same whole-file digest requirement for those hosts.
        with CONNECTIONS, urllib.request.urlopen(record['url'], timeout=90) as source, partial.open('wb') as output:
            while data := source.read(CHUNK):
                output.write(data)
    else:
        lock = threading.Lock()
        with partial.open('w+b') as output:
            output.truncate(total)

            def fetch(start):
                end = min(start + CHUNK, total) - 1
                for attempt in range(3):
                    try:
                        request = urllib.request.Request(record['url'], headers={
                            'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity',
                        })
                        with CONNECTIONS, urllib.request.urlopen(request, timeout=90) as response:
                            assert response.status == 206
                            assert response.headers.get('Content-Range') == f'bytes {start}-{end}/{total}'
                            data = response.read(end - start + 2)
                        assert len(data) == end - start + 1, 'Truncated or overlong fixture range'
                        with lock:
                            output.seek(start)
                            output.write(data)
                        return
                    except Exception:
                        if attempt == 2:
                            raise
                        time.sleep(attempt + 1)

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as workers:
                futures = [workers.submit(fetch, start) for start in range(0, total, CHUNK)]
                try:
                    for future in concurrent.futures.as_completed(futures):
                        future.result()
                except Exception:
                    for future in futures:
                        future.cancel()
                    raise
        assert partial.stat().st_size == total
    assert digest(partial) == record['sha256'], 'Original fixture SHA256 mismatch'
    partial.replace(target)
    print('Verified complete original fixture:', record['fixture'], target.stat().st_size, flush=True)
