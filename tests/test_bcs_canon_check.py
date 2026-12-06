import json
import subprocess
import unittest

from bcs_canon_check import (DecodeError, FixtureError, decode_bcs, decode_hex_allowlist,
    evaluate_fixture, format_json, format_text, load_fixture_from_text,
    parse_u32_from_uleb128, summarize)


def fixture(types=None, cases=None):
    return load_fixture_from_text(json.dumps({'types': types or {}, 'cases': cases or []}))


def case(name, typ, data, expect='ok'):
    return {'id': name, 'type': typ, 'hex': data, 'expect': expect}


class Tests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run(['python3', '-B', '-m', 'bcs_canon_check', *args], capture_output=True, text=True)

    def sample(self, name, expected):
        result = self.cli('samples/' + name + '.json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)

    def test_sample_valid_cli_and_exact_output(self):
        ids = 'bool-false bool-true u8-max u16-4660 u32-305419896 u64-one u128-one i8-neg1 i16-neg4660 i32-neg1 i64-neg1 i128-neg1 opt-some-8 opt-none vec-u16-1-2 arr-u16-3 tuple-neg1-diem enum-v0-8000 enum-v1-255 enum-v2-e map-a-b-c-d-e-f utf8-24-bytes struct-basic'.split()
        self.sample('valid', ''.join('samples/valid.json:' + i + ' ok\n' for i in ids) + 'summary: total=23 ok=23 rejected_as_expected=0 mismatches=0\n')

    def test_sample_uleb_cli_and_exact_output(self):
        rows = [('canon-1-ok','ok'),('canon-1-eof','eof at byte 1'),('canon-128-eof','eof at byte 2'),('canon-16384-eof','eof at byte 3'),('canon-9487-unit-ok','ok'),('canon-u32max-enum-index','enum-index at byte 0'),('canon-u32max-vec-maxlen','max-length at byte 0'),('reject-noncanon-80-00','uleb-noncanonical at byte 0'),('reject-overflow-2p32','uleb-overflow at byte 0'),('reject-overflow-6byte','uleb-overflow at byte 0'),('reject-maxlen-2p31','max-length at byte 0')]
        self.sample('uleb', ''.join(f'samples/uleb.json:{i} {v}\n' for i,v in rows) + 'summary: total=11 ok=2 rejected_as_expected=9 mismatches=0\n')

    def test_sample_bad_containers_cli_and_exact_output(self):
        rows = [('bad-bool-02','bool',0),('bad-opt-tag-02','option-tag',0),('bad-enum-tag-03','enum-index',0),('bad-map-unsorted','map-order',3),('bad-map-duplicate','map-order',3),('bad-opt-trailing','trailing',2),('bad-utf8','utf8',1),('bad-string-eof','eof',3)]
        self.sample('bad-containers', ''.join(f'samples/bad-containers.json:{i} {v} at byte {n}\n' for i,v,n in rows) + 'summary: total=8 ok=0 rejected_as_expected=8 mismatches=0\n')

    def test_sample_mismatch_cli_text_and_json_output(self):
        path = 'samples/mismatch-demo.json'
        text = self.cli(path)
        self.assertEqual((text.returncode, text.stdout), (1, 'samples/mismatch-demo.json:ok-bool ok\nsamples/mismatch-demo.json:unexpected-bool bool at byte 0 [mismatch: expected ok]\nsummary: total=2 ok=1 rejected_as_expected=0 mismatches=1\n'))
        result = self.cli('--json', path)
        expected = {'cases': [{'file':path,'id':'ok-bool','type':'bool','expect':'ok','actual':'ok','offset':None,'status':'ok','severity':'info','result':'ok'}, {'file':path,'id':'unexpected-bool','type':'bool','expect':'ok','actual':'bool','offset':0,'status':'mismatch','severity':'error','result':'bool at byte 0'}], 'summary':{'total':2,'ok':1,'rejected_as_expected':0,'mismatches':1}}
        self.assertEqual((result.returncode, result.stdout), (1, json.dumps(expected, indent=2)+'\n'))

    def test_cli_multi_file_order_and_summary(self):
        r = self.cli('samples/valid.json','samples/bad-containers.json')
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith('samples/valid.json:bool-false'))
        self.assertTrue(r.stdout.endswith('summary: total=31 ok=23 rejected_as_expected=8 mismatches=0\n'))

    def assert_bad_cli(self, *args):
        r = self.cli(*args)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, '')
        self.assertTrue(r.stderr)
        self.assertNotIn('Traceback', r.stderr)

    def test_cli_missing_file_arg_exits_2(self):
        self.assert_bad_cli()
        self.assert_bad_cli('--json')

    def test_cli_unknown_option_exits_2(self):
        self.assert_bad_cli('--bogus','samples/valid.json')

    def test_cli_unreadable_file_exits_2(self):
        self.assert_bad_cli('missing-file')
        self.assert_bad_cli('samples')

    def test_cli_invalid_fixtures_exit_2_even_with_json_and_prior_valid_file(self):
        for path in ('tests/fixtures/bad-json.json','tests/fixtures/unknown-type.json','tests/fixtures/odd-hex.json'):
            for prefix in ((), ('--json',), ('samples/valid.json',), ('--json','samples/valid.json')):
                self.assert_bad_cli(*prefix, path)

    def test_primitives_eof_and_valid_boundaries(self):
        for typ in ('bool','u8','u16','u32','u64','u128','i8','i16','i32','i64','i128'):
            n = 1 if typ == 'bool' else int(typ[1:]) // 8
            self.assertEqual(decode_bcs(bytes(n), typ), ('ok',None))
            self.assertEqual(decode_bcs(bytes(n-1), typ), ('eof',n-1))
        for typ in ('bytes','string'):
            self.assertEqual(decode_bcs(b'\0', typ), ('ok',None))
            self.assertEqual(decode_bcs(b'\1', typ), ('eof',1))
            self.assertEqual(decode_bcs(b'', typ), ('eof',0))

    def test_uleb_direct_values_and_5byte_edge_cases(self):
        for raw, value in [('01',1),('80 01',128),('80 80 01',16384),('8f 4a',9487),('ff ff ff ff 0f',4294967295)]:
            data = bytes.fromhex(raw)
            self.assertEqual(parse_u32_from_uleb128(data), (value,len(data)))
        for raw, error in [('80 80 80 80 00','uleb-noncanonical'),('80 80 80 80 80','uleb-overflow')]:
            with self.assertRaises(DecodeError) as e:
                parse_u32_from_uleb128(bytes.fromhex(raw))
            self.assertEqual((e.exception.code,e.exception.offset),(error,0))

    def test_string_truncated_invalid_utf8_prefers_eof(self):
        self.assertEqual(decode_bcs(bytes.fromhex('03 c3 28'),'string'),('eof',3))

    def test_string_utf8_offset_after_multibyte_length(self):
        self.assertEqual(decode_bcs(bytes.fromhex('80 01') + b'\xff'*128,'string'),('utf8',2))

    def test_zero_sized_vec_and_array_o1_short_circuit(self):
        self.assertEqual(decode_bcs(bytes.fromhex('ff ff ff ff 07'),{'vec':{'tuple':[]}}),('ok',None))
        self.assertEqual(decode_bcs(bytes.fromhex('ff ff ff ff 07'),{'vec':'u8'}),('eof',5))
        self.assertEqual(decode_bcs(b'',{'array':[{'tuple':[]},2147483647]}),('ok',None))

    def test_depth_500_passes_and_501_fails_iteratively(self):
        deep = '{"types":{"Deep":' + '{"option":' * 1000 + '"u8"' + '}' * 1000 + '},"cases":[{"id":"deep","type":"Deep","hex":"' + '01 ' * 1000 + '00","expect":"ok"}]}'
        self.assertEqual(evaluate_fixture(load_fixture_from_text(deep))[0]['actual'], 'ok')
        types = {'Tree':{'struct':[['child',{'option':{'ref':'Tree'}}]]}}
        self.assertEqual(decode_bcs(b'\1'*499+b'\0','Tree',types),('ok',None))
        self.assertEqual(decode_bcs(b'\1'*500+b'\0','Tree',types),('depth',500))

    def test_depth_sibling_501_structs_and_zero_len_at_limit(self):
        self.assertEqual(decode_bcs(bytes.fromhex('f5 03'),{'vec':{'struct':[]}}),('ok',None))
        for sequence, data in [({'vec':{'struct':[]}},b'\0'),({'array':[{'struct':[]},0]},b'')]:
            types={'S':{'struct':[['x',{'option':{'ref':'S'}}],['y',sequence]]}}
            self.assertEqual(decode_bcs(b'\1'*499+b'\0'+data*500,'S',types),('ok',None))
        self.assertEqual(decode_bcs(b'','S',{'S':{'struct':[['a',{'ref':'S'}]]}}),('depth',0))

    def test_enum_depth_and_empty_enum(self):
        types={'E':{'enum':[['End',None],['Next',{'ref':'E'}]]}}
        self.assertEqual(decode_bcs(b'\1'*499+b'\0','E',types),('ok',None))
        self.assertEqual(decode_bcs(b'\1'*500+b'\0','E',types),('depth',500))
        self.assertEqual(decode_bcs(b'\0',{'enum':[]}),('enum-index',0))

    def test_map_raw_bcs_key_order_and_duplicate_unit_key(self):
        schema={'map':['u16','u8']}
        self.assertEqual(decode_bcs(bytes.fromhex('02 00 01 aa 01 00 bb'),schema),('ok',None))
        self.assertEqual(decode_bcs(bytes.fromhex('02 01 00 aa 00 01 bb'),schema),('map-order',4))
        self.assertEqual(decode_bcs(bytes.fromhex('02 10 20'),{'map':[{'tuple':[]},'u8']}),('map-order',2))

    def test_map_order_checked_before_value_and_nested_maps(self):
        self.assertEqual(decode_bcs(bytes.fromhex('02 05 00 05 02'),{'map':['u8','bool']}),('map-order',3))
        schema={'map':[{'map':['string','u8']},'u8']}
        self.assertEqual(decode_bcs(bytes.fromhex('02 01 01 61 00 00 01 01 62 00 00'),schema),('ok',None))
        self.assertEqual(decode_bcs(bytes.fromhex('02 01 01 62 00 00 01 01 61 00 00'),schema),('map-order',6))

    def test_trailing_bytes_offset(self):
        for data, typ, offset in [(b'\0\0','u8',1),(b'\0\0',{'struct':[['a','u8']]},1),(b'\0',{'tuple':[]},0)]:
            self.assertEqual(decode_bcs(data,typ),('trailing',offset))

    def test_mismatch_unexpected_ok_and_wrong_error_code(self):
        cases=evaluate_fixture(fixture(cases=[case('a','bool','00','bool'),case('b','string','01 ff','eof')]))
        self.assertEqual([(x['actual'],x['status'],x['severity']) for x in cases],[('ok','mismatch','error'),('utf8','mismatch','error')])

    def test_schema_rejects_duplicate_json_keys_and_nan_and_extra_keys(self):
        for middle in ('{"option":"u8","option":"u8"}', 'NaN', 'Infinity', '-Infinity', '[1,]', '{"x":1,}'):
            text = '{"types":{"Deep":' + '{"option":' * 1000 + middle + '}' * 1000 + '},"cases":[]}'
            with self.assertRaises(FixtureError): load_fixture_from_text(text)
        for text in ('{"types":{},"types":{},"cases":[]}','{"types":{},"cases":[],"x":NaN}','{"types":{},"cases":[],"x":Infinity}','{"types":{}}','{"types":{},"cases":[],"x":0}',json.dumps({'types':{},'cases':[dict(case('x','u8',''),extra=1)]}),json.dumps({'types':{},'cases':[case('x','u8','','bad')]})):
            with self.assertRaises(FixtureError): load_fixture_from_text(text)

    def test_schema_rejects_unsupported_and_shadowed_and_unknown_types(self):
        for types, cases in [({},[case('x',x,'')]) for x in ('f32','f64','char','set','unknown')] + [({'u8':'bool'},[]),({'A':{'ref':'u8'}},[]),({'A':{'ref':'missing'}},[]),({'A':{'struct':[['x','u8'],['x','bool']]}},[]),({'A':{'enum':[['x',None],['x',None]]}},[]),({'A':{'array':['u8',True]}},[])]:
            with self.assertRaises(FixtureError): fixture(types,cases)

    def test_schema_cycle_validation(self):
        for schema in ({'ref':'A'},{'tuple':[{'ref':'A'}]},{'array':[{'ref':'A'},1]}):
            with self.assertRaises(FixtureError): fixture({'A':schema})
        for schema in ({'array':[{'ref':'A'},0]},{'struct':[['x',{'ref':'A'}]]},{'enum':[['x',{'ref':'A'}]]},{'option':{'ref':'A'}},{'vec':{'ref':'A'}},{'map':['u8',{'ref':'A'}]}):
            fixture({'A':schema})
        self.assertEqual(decode_bcs(b'','A',{'A':{'array':[{'ref':'A'},0]}}),('ok',None))

    def test_hex_and_id_fail_closed_allowlists(self):
        for text in ('0x01','01_02','0f 1','01\u00a0','01\v','01\f'):
            with self.assertRaises(FixtureError): decode_hex_allowlist(text)
        self.assertEqual(decode_hex_allowlist(' 01\t02\n'),b'\1\2')
        self.assertEqual(decode_hex_allowlist(''),b'')
        for cases in ([case('a b','u8','')],[case('a\n','u8','')],[case('a','u8',''),case('a','u8','')]):
            with self.assertRaises(FixtureError): fixture(cases=cases)

    def test_empty_cases_and_empty_types_allowed(self):
        self.assertEqual(summarize(evaluate_fixture(fixture())),{'total':0,'ok':0,'rejected_as_expected':0,'mismatches':0})
