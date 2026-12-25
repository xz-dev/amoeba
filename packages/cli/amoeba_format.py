"""Explicit per-file writes. A dialect supplies syntax information, never file access."""

import json
import os
import re
import stat
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from amoeba_sdk import Unsupported, format_source


def _same_file(before, after):
    return (os.path.samestat(before, after) and before.st_size == after.st_size
            and before.st_mtime_ns == after.st_mtime_ns and before.st_ctime_ns == after.st_ctime_ns)


def _replace(parent, name, before, data):
    # Reject ambiguous ownership and shared inodes instead of breaking a link or changing owners.
    if before.st_nlink != 1 or before.st_uid != os.geteuid() or not before.st_mode & stat.S_IWUSR:
        raise OSError('需要当前用户拥有的可写单链接文件')
    temp = '.amoeba-' + uuid4().hex
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(fd, before.st_mode & 0o777)
            os.fsync(fd)
        if not _same_file(before, os.stat(name, dir_fd=parent, follow_symlinks=False)):
            raise OSError('排印期间文件被替换或修改，请重新检查')
        os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
    except BaseException:
        os.unlink(temp, dir_fd=parent)
        raise


def format_path(path, read_layout, spellings):
    """Open each path component without following links. Continue past damaged siblings."""
    files = []
    if not hasattr(os, 'O_NOFOLLOW') or os.open not in os.supports_dir_fd:
        raise OSError('此宿主不支持安全的逐级访问，未写回')
    directory = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def visit(parent, name, path, *, explicit=False):
        label = str(path)
        try:
            item = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISDIR(item.st_mode):
                folder = os.open(name, directory, dir_fd=parent)
                try:
                    for child in sorted(os.listdir(folder)):
                        visit(folder, child, path / child)
                finally:
                    os.close(folder)
                return
            if not explicit and (stat.S_ISLNK(item.st_mode) or path.suffix != '.al'):
                return
            if not stat.S_ISREG(item.st_mode):
                raise OSError('只接受普通文件或目录，不跟随链接')
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY, dir_fd=parent)
            with os.fdopen(fd, 'rb') as stream:
                if not _same_file(item, os.fstat(fd)):
                    raise OSError('读取前文件发生变化')
                text = stream.read().decode('utf-8')
            result = format_source(text, label, read_layout, spellings)
            if result != text:
                _replace(parent, name, item, result.encode('utf-8'))
            files.append({'file': label, 'status': 'changed' if result != text else 'unchanged'})
        except Unsupported as exc:
            prefix = re.split(r'\r\n|[\r\n]', text[:exc.span.start])
            files.append({'file': label, 'status': 'error', 'message': str(exc),
                          'line': len(prefix), 'column': len(prefix[-1]) + 1})
        except (OSError, UnicodeError, RecursionError) as exc:
            files.append({'file': label, 'status': 'error', 'message': str(exc)})

    path = Path(path).absolute()
    with ExitStack() as stack:
        parent = os.open(path.anchor, directory)
        stack.callback(os.close, parent)
        for part in path.parts[1:-1]:
            parent = os.open(part, directory, dir_fd=parent)
            stack.callback(os.close, parent)
        visit(parent, path.name or '.', path, explicit=True)
    return files


def command(options):
    from amoeba_frontend import SPELLINGS, read_layout

    try:
        files = format_path(options.format, read_layout, SPELLINGS)
    except OSError as exc:
        files = [{'file': str(options.format), 'status': 'error', 'message': str(exc)}]
    failed = not files or any(item['status'] == 'error' for item in files)
    if options.json:
        print(json.dumps({'action': 'format', 'files': files, 'status': 'error' if failed else 'ok'}, ensure_ascii=False))
    else:
        if not files:
            print('未找到可排印的 .al 文件')
        for item in files:
            where = item['file']
            if 'line' in item:
                where += f":{item['line']}:{item['column']}"
            if item['status'] == 'error':
                print(f"{where} 未写回：{item['message']}")
            else:
                print(where, '已排印' if item['status'] == 'changed' else '无需改动')
    return int(failed)
