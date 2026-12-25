"""Read the project's py3-none-any setuptools wheels without loading their code."""

import csv
import re
import stat
import zlib
from base64 import urlsafe_b64encode
from email.parser import Parser
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile


def read_entries(text):
    groups = set()
    entries = {}
    group = None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        section = re.fullmatch(r'\[(\w+(?:\.\w+)*)\]', line)
        if section:
            group = section[1]
            if group in groups:
                raise ValueError(f'duplicate entry group: {group}')
            groups.add(group)
            continue
        name, _, value = map(str.strip, line.partition('='))
        if (not group or not re.fullmatch(r'[\w.-]+', name) or (group, name) in entries
                or not re.fullmatch(r'\w+(?:\.\w+)*(?::\w+(?:\.\w+)*)?', value)):
            raise ValueError(f'invalid or duplicate entry: {line}')
        entries[group, name] = value
    return sorted((group, name, value) for (group, name), value in entries.items())


def _contents(archive, directory):
    members = {}
    info = {}
    expected = {}
    for item in archive.infolist():
        path = item.filename
        parts = path.split('/')
        if item.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
            raise ValueError(f"unsupported compression: {path}")
        if (path != item.orig_filename or '\\' in path or ':' in path
                or any(part in ('', '.', '..') for part in parts)
                or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                or path in expected):
            raise ValueError(f'unsafe or duplicate wheel member: {path!r}')
        data = archive.read(item)
        digest = sha256(data)
        encoded = urlsafe_b64encode(digest.digest()).decode().rstrip('=')
        expected[path] = [f'sha256={encoded}', str(len(data))]
        if parts[0].lower().endswith('.dist-info'):
            if (parts[0] != directory or len(parts) != 2 or parts[1] not in
                    ('METADATA', 'WHEEL', 'RECORD', 'entry_points.txt', 'top_level.txt')):
                raise ValueError(f'unsupported wheel metadata: {path}')
            info[parts[1]] = data.decode('utf-8')
        else:
            members[path] = digest.hexdigest()

    if not {'METADATA', 'WHEEL', 'RECORD'} <= info.keys():
        raise ValueError(f'incomplete {directory}')
    expected[f'{directory}/RECORD'] = ['', '']
    for row in csv.reader(StringIO(info['RECORD'], newline=''), strict=True):
        if len(row) != 3 or expected.pop(row[0], None) != row[1:]:
            raise ValueError(f'invalid RECORD row: {row}')
    if expected:
        raise ValueError(f'missing RECORD row: {next(iter(expected))}')
    return members, info


def read_wheel(path: Path) -> dict:
    match = re.fullmatch(r'([a-z0-9]+(?:_[a-z0-9]+)*)-(\d+(?:\.\d+)*)-py3-none-any\.whl', path.name)
    if not match:
        raise ValueError(f'unsupported wheel filename: {path.name}')
    distribution, version = match.groups()
    raw = path.read_bytes()
    try:
        with ZipFile(BytesIO(raw)) as archive:
            members, info = _contents(archive, f'{distribution}-{version}.dist-info')
    except (BadZipFile, csv.Error, EOFError, RuntimeError, zlib.error) as error:
        raise ValueError(f'invalid wheel {path.name}: {error}') from error

    wheel = Parser().parsestr(info['WHEEL'], headersonly=True)
    metadata = Parser().parsestr(info['METADATA'], headersonly=True)
    if (wheel.defects or wheel.get_all('Wheel-Version') != ['1.0']
            or wheel.get_all('Root-Is-Purelib') != ['true'] or wheel.get_all('Tag') != ['py3-none-any']):
        raise ValueError(f'unsupported WHEEL: {path.name}')
    names = metadata.get_all('Name', [])
    if (metadata.defects or len(names) != 1 or re.sub('[-_.]+', '_', names[0].lower()) != distribution
            or metadata.get_all('Version') != [version]):
        raise ValueError(f'inconsistent METADATA: {path.name}')
    return {
        'name': distribution.replace('_', '-'), 'version': version, 'sha256': sha256(raw).hexdigest(),
        'members': members, 'entries': read_entries(info.get('entry_points.txt', '')),
        'extras': sorted(metadata.get_all('Provides-Extra', [])),
        'requires': sorted(metadata.get_all('Requires-Dist', [])),
    }
