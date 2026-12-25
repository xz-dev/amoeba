"""Read a selected Git path and its parent edges without checking out or executing it."""

import os
from pathlib import PurePosixPath
import re
import shutil
import subprocess
from urllib.parse import urlsplit


def _path(name):
    if not isinstance(name, str) or '\x00' in name:
        raise ValueError('沿革只接受仓库内的相对文件路径')
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or '..' in path.parts or str(path).startswith('-'):
        raise ValueError('沿革只接受仓库内的相对文件路径')
    return str(path)


def _reader(root):
    git = shutil.which('git', path=os.defpath)
    if not git:
        raise ValueError('未找到本地 Git')
    if not (root / '.git').is_dir() or (root / '.git').is_symlink():
        raise ValueError('请指定含本地 .git 目录的仓库根，不自动查找上级仓库')
    # No inherited repository selectors, lazy network fetch, pager, hooks or worktree monitor.
    env = dict(PATH=os.defpath, LC_ALL='C', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='')
    prefix = [git, '--no-pager', '--no-lazy-fetch', '--no-replace-objects', '--literal-pathspecs',
              '--git-dir=.git', '-c', 'core.hooksPath=' + os.devnull, '-c', 'core.fsmonitor=false']

    def read(*args, optional=False):
        try:
            p = subprocess.run([*prefix, *args], cwd=root, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
        except subprocess.TimeoutExpired as error:
            raise ValueError('读取本地 Git 超时，未核实该段历史') from error
        if p.returncode:
            if optional:
                return None
            raise ValueError(f'无法从本地 Git 读取 {args[0]}，请核对修订及对象是否齐全')
        return p.stdout.decode('utf-8', errors='replace')

    return read


def _blob(read, revision, path, *, document=False):
    row = read('ls-tree', '-z', revision, '--', path)
    if not row:
        return None
    mode, kind, oid = row.partition('\t')[0].split()
    if kind != 'blob' or mode == '120000':
        raise ValueError(f'请选择普通文件：{path}')
    # A tree can still name a blob that is absent in a partial checkout.
    if read('cat-file', '-t', oid, optional=True) != 'blob\n':
        if document:
            return None
        raise ValueError(f'本地缺少 {revision} 的文件对象：{path}，未读取工作树')
    return oid


def _document(read, revision, link):
    if not isinstance(link, str) or not link.strip():
        raise ValueError('文档链接不能为空')
    if link.lower().startswith(('https://', 'http://')):
        url = urlsplit(link)
        if not url.hostname or url.username is not None:
            raise ValueError('请提供不含登录凭据的文档链接')
        return dict(link=link, status='not_fetched')
    path = _path(link.partition('#')[0])
    blob = _blob(read, revision, path, document=True)
    return dict(link=link, revision=revision, blob=blob, status='file_found' if blob else 'missing')


def trace(root, note, *, patch=False, documents=(), inference=None, decision=None, reopening=False):
    """Return facts for display and a compact reference for reopening the same revision."""
    if (note.keys() - {'evolution', 'revision', 'documents', 'inference', 'decision'}
            or not isinstance(note.get('documents', []), list)):
        raise ValueError('沿革笔记只接受版本、文件、文档链接、推断与取舍')
    path = _path(note['evolution'])
    ref = note.get('revision')
    if reopening and (not isinstance(ref, str) or not re.fullmatch(r'[0-9a-f]{40}(?:[0-9a-f]{24})?', ref)):
        raise ValueError('沿革笔记须固定完整提交号，不跟随分支')
    note = dict(note)
    if documents:
        note['documents'] = [*note.get('documents', []), *documents]
    for key, value in [('inference', inference), ('decision', decision)]:
        if value is not None:
            note[key] = value
        if key in note and (not isinstance(note[key], str) or not note[key].strip()):
            raise ValueError('推断与取舍须为非空文本')
    if ref is not None and (not isinstance(ref, str) or not re.fullmatch(r'[\w][\w./~^-]*', ref)):
        raise ValueError('请使用本地提交号或引用名')
    read = _reader(root)
    tip = read('rev-parse', '--verify', '--end-of-options', (ref or 'HEAD') + '^{commit}').strip()
    if reopening and tip != ref:
        raise ValueError('无法在本地按笔记中的完整提交号重开')
    # A missing ancestor can break log even when the selected commit is readable.
    log = read('log', '--no-show-signature', '--no-patch', '--no-ext-diff', '--no-textconv',
               '--no-color', '--no-notes', '--no-decorate', '-n', '10', '--format=%H%x09%s',
               tip, '--', path, optional=True)
    recent = [dict(revision=line.partition('\t')[0], subject=line.partition('\t')[2])
              for line in (log or '').split('\n') if line]
    if log == '' and not ref:
        raise ValueError(f'在本地提交中未找到 {path}，未读取工作树或推断改名')
    revision = tip if ref or log is None else recent[0]['revision']
    header, _, message = read('cat-file', 'commit', revision).partition('\n\n')
    # Read actual parents, even when a shallow checkout hides them from git log.
    parents = [line[7:] for line in header.splitlines() if line.startswith('parent ')]
    after = _blob(read, revision, path)
    edges = []
    for parent in parents:
        edge = dict(revision=parent)
        edges.append(edge)
        if read('cat-file', '-e', parent + '^{commit}', optional=True) is None:
            edge['change'] = 'missing_parent'
            continue
        before = _blob(read, parent, path)
        change = ('unchanged' if before == after else 'added' if before is None
                  else 'deleted' if after is None else 'modified')
        edge.update(change=change, before=before, after=after)
        if patch:
            edge['patch'] = read('--attr-source=' + revision, 'diff', '--no-color', '--no-textconv',
                                 '--no-ext-diff', '--no-renames', parent, revision, '--', path)
    if after is None and not any(e.get('before') or e['change'] == 'missing_parent' for e in edges):
        raise ValueError(f'{revision} 及其父本中没有该文件：{path}')
    documents = [_document(read, revision, link) for link in note.get('documents', [])]
    gaps = [e['revision'] for e in edges if e['change'] == 'missing_parent']
    if log is None:
        gaps.append('git log')
    gaps.extend(d['link'] for d in documents if d['status'] == 'missing')
    compact = dict(note, evolution=path, revision=revision)
    result = dict(status='history', real_observation='not_observed', file=path, revision=revision,
                  blob=after, subject=message.partition('\n')[0], message=message.rstrip(),
                  parents=edges, recent=recent, documents=documents, gaps=gaps,
                  inference=note.get('inference'), decision=note.get('decision'), note=compact)
    if patch and not parents:
        result['initial'] = read('cat-file', 'blob', after)
    return result


def describe(report):
    lines = [f"{report['file']} @ {report['revision']}（本地 Git，未运行项目）",
             '提交说明：' + (report['message'] or '未提供')]
    changes = {'unchanged': '内容未变', 'added': '新增', 'deleted': '删除',
               'modified': '内容改变', 'missing_parent': '本地缺少父本，差异未核'}
    if not report['parents']:
        lines.append('根提交，无父本。')
    if 'initial' in report:
        lines.append(report['initial'])
    for parent in report['parents']:
        lines.append(f"父本 {parent['revision']}：{changes[parent['change']]}")
        if parent.get('patch'):
            lines.append(parent['patch'].rstrip('\n'))
    for doc in report['documents']:
        state = {'missing': '缺文件', 'file_found': '同版文件，章节待查', 'not_fetched': '未访问'}
        lines.append(f"关联文档（{state[doc['status']]}）：{doc['link']}")
    if report['decision']:
        lines.append('另记取舍：' + report['decision'])
    if report['inference']:
        lines.append('事后推断，非作者原话：' + report['inference'])
    lines.append('未自动判定动机。可用 --patch 回查代码与注释，--rev 选择另一提交。')
    if 'git log' in report['gaps']:
        lines.append('本地历史不完整，仅列所选提交及可查父本，未确定最近一次改动。')
    elif report['recent']:
        lines.append('该路径最近的改动（至多 10 条，不推断首次引入）：')
    lines.extend(f"  {r['revision'][:12]} {r['subject']}" for r in report['recent'])
    return '\n'.join(lines)
