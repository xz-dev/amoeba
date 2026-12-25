"""Independent, in-memory payloads for the self-inventory wheel reader."""

import base64
import hashlib
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from self.wheel_inputs import read_wheel

INFO = 'tiny_pkg-1.0.dist-info/'
METADATA = 'Metadata-Version: 2.4\nName: Tiny.Pkg\nVersion: 1.0\n'
WHEEL = 'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n'
ENTRIES = '[console_scripts]\ntiny = tiny:main\n[amoeba.tools]\nz = tiny:z\na = tiny:a\n'


class WheelInputsTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'tiny_pkg-1.0-py3-none-any.whl'
        self.files = {'tiny.py': b'raise AssertionError', 'private.al': b'model', 'unknown': b'\xff',
                      INFO + 'METADATA': METADATA.encode(), INFO + 'WHEEL': WHEEL.encode()}

    def write(self, change=None):
        rows = []
        for name, content in self.files.items():
            digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode()[:-1]
            rows.append(f'{name},sha256={digest},{len(content)}')
        rows.append(INFO + 'RECORD,,')
        if change:
            change(rows)
        with ZipFile(self.path, 'w') as archive:
            for name, content in self.files.items():
                archive.writestr(name, content)
            archive.writestr(INFO + 'RECORD', '\n'.join(rows))

    def test_read_wheel(self):
        self.files[INFO + 'entry_points.txt'] = ENTRIES.encode()
        self.files[INFO + 'METADATA'] += (b'Provides-Extra: z\nProvides-Extra: a\n'
                                          b'Requires-Dist: z; extra == "z"\nRequires-Dist: a\n')
        self.write()
        result = read_wheel(self.path)
        json.dumps(result)
        self.assertEqual(result, {
            'name': 'tiny-pkg', 'version': '1.0', 'sha256': hashlib.sha256(self.path.read_bytes()).hexdigest(),
            'members': {name: hashlib.sha256(self.files[name]).hexdigest()
                        for name in ('tiny.py', 'private.al', 'unknown')},
            'entries': [('amoeba.tools', 'a', 'tiny:a'), ('amoeba.tools', 'z', 'tiny:z'),
                        ('console_scripts', 'tiny', 'tiny:main')],
            'extras': ['a', 'z'], 'requires': ['a', 'z; extra == "z"'],
        })

    def test_bad_members(self):
        for name in ('../hidden', '/abs', 'a/./b', 'a//b', 'C:/bad', 'a\\b',
                     'other.dist-info/METADATA', INFO + 'hidden.py'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.files[name] = b''
                self.write()
                del self.files[name]
                read_wheel(self.path)
        self.write()
        self.assertEqual(read_wheel(self.path)['entries'], [])
        with ZipFile(self.path, 'a') as archive, self.assertWarns(UserWarning):
            archive.writestr('tiny.py', self.files['tiny.py'])
        with self.assertRaises(ValueError):
            read_wheel(self.path)

    def test_metadata_with_valid_record(self):
        for key, text in [('METADATA', METADATA.replace('Tiny', 'Other')),
                          ('METADATA', METADATA.replace('1.0', '2.0')),
                          ('METADATA', METADATA + 'Version: 1.0\n'),
                          ('WHEEL', WHEEL.replace('true', 'false')),
                          ('entry_points.txt', ENTRIES + 'a = tiny:b'),
                          ('entry_points.txt', ENTRIES + '[amoeba.tools]\nb = tiny:b')]:
            with self.subTest(text=text):
                original = self.files.copy()
                self.files[INFO + key] = text.encode()
                self.write()
                self.files = original
                with self.assertRaises(ValueError):
                    read_wheel(self.path)

    def test_record_must_match_exactly(self):
        for change in (lambda rows: rows.pop(0), lambda rows: rows.pop(),
                       lambda rows: rows.append(rows[0]), lambda rows: rows.append('ghost,,'),
                       lambda rows: rows.__setitem__(0, rows[0] + '0'),
                       lambda rows: rows.__setitem__(0, rows[0].replace('sha256=', 'sha256=x'))):
            with self.subTest(change=change):
                self.write(change)
                with self.assertRaises(ValueError):
                    read_wheel(self.path)

    def test_corrupt_zip(self):
        self.path.write_bytes(b'not a wheel')
        with self.assertRaises(ValueError):
            read_wheel(self.path)
