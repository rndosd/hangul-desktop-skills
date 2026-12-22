import tempfile
from pathlib import Path
import unittest
from zipfile import ZipFile
import diagnose_binary_references as d
import hancom_completion_gate as g


class AssetDiagnosisTest(unittest.TestCase):
    def test_classification_and_unchanged_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp)/'a.hwpx', Path(tmp)/'b.hwpx'
            def make(path, prefix='', asset='A', width='10', rename=False):
                identity = 'renamed' if rename else 'asset'
                with ZipFile(path, 'w') as z:
                    z.writestr('Contents/content.hpf', f'<package><manifest><item id="s" href="Contents/section0.xml"/><item id="{identity}" href="BinData/{identity}.bin"/></manifest><spine><itemref idref="s"/></spine></package>')
                    z.writestr('Contents/section0.xml', f'<section>{prefix}<pic width="{width}"><img binaryItemIDRef="{identity}"/></pic></section>')
                    z.writestr(f'BinData/{identity}.bin', asset.encode())
            make(a)
            for kwargs, expected in [({}, 'identical_owner_subtree_and_path'),
                                     ({'rename': True}, 'identical_owner_subtree_and_path'),
                                     ({'prefix': '<run/>'}, 'identical_owner_subtree_at_different_xml_path'),
                                     ({'width': '20'}, 'owner_subtree_changed'),
                                     ({'asset': 'B'}, 'payload_changed_at_owner_ordinal')]:
                make(b, **kwargs)
                result = d.diagnose(a, b)
                self.assertEqual(result['summary'], {expected: 1})
                self.assertEqual(result['status'], 'diagnostic_only')
            make(b, prefix='<run/>')
            self.assertTrue(g.compare(a, b)['invariants']['binaryReferences'])
            make(b, asset='B')
            self.assertFalse(g.compare(a, b)['invariants']['binaryReferences'])

    def make_package(self, path, content):
        with ZipFile(path, 'w') as z:
            z.writestr('Contents/content.hpf', '<package><manifest><item id="s" href="Contents/section0.xml"/>'
                       '<item id="asset" href="BinData/image.bin"/></manifest><spine><itemref idref="s"/></spine></package>')
            z.writestr('Contents/section0.xml', '<section>'+content+'</section>')
            z.writestr('BinData/image.bin', b'image')

    def test_unknown_owner_is_not_promoted(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'a.hwpx'
            self.make_package(p, '<img binaryItemIDRef=""/>')
            self.assertEqual(d.diagnose(p, p)['summary'], {})
            self.make_package(p, '<img binaryItemIDRef="asset"/>')
            self.assertEqual(d.diagnose(p, p)['summary'], {'unresolved_owner_or_reference_count': 1})

    def test_multiple_references_and_missing_owner_stay_unresolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp)/'a.hwpx', Path(tmp)/'b.hwpx'
            for path in (a, b):
                self.make_package(path, '<pic><img binaryItemIDRef="asset"/><img binaryItemIDRef="asset"/></pic>')
            self.assertEqual(d.diagnose(a, b)['summary'], {'unresolved_owner_or_reference_count': 1})
            self.make_package(b, '')
            self.assertEqual(d.diagnose(a, b)['summary'], {'unresolved_owner_or_reference_count': 1})


if __name__ == '__main__':
    unittest.main(verbosity=2)
