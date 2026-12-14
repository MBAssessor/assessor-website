"""Synthetic Office structure sidecar tests; no customer files or services."""
import io
import json
import unittest
from unittest.mock import patch
import zipfile

from app.domain.drafts import document_text_worker as worker
from app.domain.drafts.text_extract import extract_clean_document, validate_structured_rows


NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'


def docx_table(rows):
    xml = f'<w:document xmlns:w="{NS}"><w:body><w:tbl>' + ''.join(rows) + '</w:tbl></w:body></w:document>'
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('word/document.xml', xml)
    return output.getvalue()


def cell(text, extra=''):
    return f'<w:tc>{extra}<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc>'


def row(*cells):
    return '<w:tr>' + ''.join(cells) + '</w:tr>'


class StructuredRowsTests(unittest.TestCase):
    def test_xlsx_blank_column_formula_and_hidden_sheet(self):
        import openpyxl
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = 'Visible'
        sheet['A1'] = 'Invoice No'
        sheet['C1'] = 'SYN-123'
        sheet['D1'] = '=2+2'
        hidden = book.create_sheet('Hidden')
        hidden['A1'] = 'SECRET-SYNTHETIC'
        hidden.sheet_state = 'hidden'
        output = io.BytesIO()
        book.save(output)
        result = extract_clean_document(output.getvalue(), 'invoice.xlsx', 'application/octet-stream')
        self.assertEqual(result['method'], 'xlsx_cells', result)
        self.assertEqual(result['text'], 'Invoice No: SYN-123')
        self.assertNotIn('SECRET-SYNTHETIC', str(result))
        self.assertEqual(result['structured_rows'], [{
            'source': {'kind': 'xlsx', 'sheet': 'Visible', 'row': 1},
            'cells': [
                {'column': 1, 'coordinate': 'A1', 'text': 'Invoice No', 'kind': 'literal'},
                {'column': 2, 'coordinate': 'B1', 'text': '', 'kind': 'literal'},
                {'column': 3, 'coordinate': 'C1', 'text': 'SYN-123', 'kind': 'literal'},
                {'column': 4, 'coordinate': 'D1', 'text': '', 'kind': 'formula_unresolved'},
            ], 'structure_uncertain': False,
        }])
        self.assertFalse(result['structured_rows_limited'])
        self.assertTrue(any('formula_requires_review' in warning for warning in result['warnings']))

    def test_docx_physical_three_cell_row_and_merge_uncertainty(self):
        merged = cell('Merged', '<w:tcPr><w:gridSpan w:val="2"/></w:tcPr>')
        result = extract_clean_document(docx_table([
            row(cell('Item'), cell('Price'), cell('Currency')),
            row(merged, cell('EUR')),
        ]), 'invoice.docx', 'application/octet-stream')
        self.assertEqual(result['method'], 'docx_xml', result)
        self.assertNotIn('Item: Price', result['text'])  # legacy flat text only joins two-cell rows
        self.assertEqual(result['structured_rows'][0]['source'],
                         {'kind': 'docx', 'part': 'word/document.xml', 'table': 1, 'row': 1})
        self.assertEqual([c['text'] for c in result['structured_rows'][0]['cells']], ['Item', 'Price', 'Currency'])
        self.assertFalse(result['structured_rows'][0]['structure_uncertain'])
        self.assertTrue(result['structured_rows'][1]['structure_uncertain'])
        self.assertEqual(result['structured_rows'][1]['cells'][0]['column'], 1)

    def test_docx_nested_table_is_uncertain_at_both_levels(self):
        inner = '<w:tbl>' + row(cell('Inside')) + '</w:tbl>'
        result = worker.word_xml(docx_table([row(cell('Outer', inner))]))
        self.assertEqual(len(result['structured_rows']), 2)
        self.assertTrue(all(item['structure_uncertain'] for item in result['structured_rows']))
        self.assertEqual([item['source']['table'] for item in result['structured_rows']], [1, 2])

    def test_xls_values_are_only_cached_or_literal(self):
        class FakeSheet:
            visibility = 0
            name = 'Visible'
            nrows = 1

            def row(self, number):
                from types import SimpleNamespace
                return [SimpleNamespace(value='Amount', ctype=1), SimpleNamespace(value='', ctype=0),
                        SimpleNamespace(value=123.45, ctype=2)]

        class FakeBook:
            nsheets = 1
            datemode = 0

            def sheets(self):
                return [FakeSheet()]

            def release_resources(self):
                pass

        with patch('xlrd.open_workbook', return_value=FakeBook()):
            result = worker.excel(b'synthetic', '.xls')
        self.assertEqual([cell['kind'] for cell in result['structured_rows'][0]['cells']],
                         ['cached_or_literal'] * 3)
        self.assertEqual([cell['text'] for cell in result['structured_rows'][0]['cells']],
                         ['Amount', '', '123.45'])
        self.assertTrue(any('xls_cached_values' in warning for warning in result['warnings']))

    def test_limits_keep_prior_complete_rows_without_changing_flat_text(self):
        import openpyxl
        book = openpyxl.Workbook()
        sheet = book.active
        for number in range(1, 203):
            sheet.cell(number, 1, f'R{number}')
        output = io.BytesIO()
        book.save(output)
        result = worker.excel(output.getvalue(), '.xlsx')
        self.assertEqual(len(result['structured_rows']), 200)
        self.assertTrue(result['structured_rows_limited'])
        self.assertIn('R202', result['text'])
        too_wide = worker.word_xml(docx_table([row(cell('Prior')), row(*[cell('X') for _ in range(41)])]))
        self.assertEqual(len(too_wide['structured_rows']), 1)
        self.assertTrue(too_wide['structured_rows_limited'])
        long = worker.word_xml(docx_table([row(cell('A')), row(cell('X' * 1001))]))
        self.assertEqual(len(long['structured_rows']), 1)
        self.assertTrue(long['structured_rows_limited'])

    def test_total_cell_and_character_budgets_stop_before_overflow(self):
        cell_budget = worker.word_xml(docx_table([row(*[cell('X') for _ in range(40)]) for _ in range(51)]))
        self.assertEqual(len(cell_budget['structured_rows']), 50)
        self.assertTrue(cell_budget['structured_rows_limited'])
        char_budget = worker.word_xml(docx_table([row(cell('X' * 1000)) for _ in range(41)]))
        self.assertEqual(len(char_budget['structured_rows']), 40)
        self.assertTrue(char_budget['structured_rows_limited'])

    def test_wrapper_rejects_malformed_sidecar_and_accepts_legacy_missing(self):
        plain = extract_clean_document(b'synthetic plain text', 'note.txt', 'text/plain')
        self.assertEqual((plain['structured_rows'], plain['structured_rows_limited']), ([], False))
        good = {'text': 'synthetic', 'warnings': [], 'locations': [], 'method': 'xlsx_cells'}
        from types import SimpleNamespace
        with patch('app.domain.drafts.text_extract.subprocess.run',
                   return_value=SimpleNamespace(returncode=0, stdout=json.dumps(good).encode())):
            legacy = extract_clean_document(b'', 'invoice.xlsx', 'application/octet-stream')
        self.assertEqual((legacy['structured_rows'], legacy['structured_rows_limited']), ([], False))
        valid_row = {'source': {'kind': 'xlsx', 'sheet': 'Sheet', 'row': 1},
                     'cells': [{'column': 1, 'coordinate': 'A1', 'text': 'A', 'kind': 'literal'}],
                     'structure_uncertain': False}
        mutations = [
            ({'structured_rows': [dict(valid_row, extra='bad')]}, 'extra metadata'),
            ({'structured_rows': [dict(valid_row, source=dict(valid_row['source'], row=True))]}, 'boolean row'),
            ({'structured_rows': [dict(valid_row, cells=[dict(valid_row['cells'][0], column=True)])]}, 'boolean column'),
            ({'structured_rows': [dict(valid_row, cells=[dict(valid_row['cells'][0], text='X' * 1001)])]}, 'cell bound'),
            ({'structured_rows': [dict(valid_row, cells=[dict(valid_row['cells'][0], kind='formula_unresolved')])]}, 'formula value'),
            ({'structured_rows': [dict(valid_row, cells=[dict(valid_row['cells'][0], coordinate='B1')])]}, 'coordinate'),
            ({'structured_rows_limited': 1}, 'boolean limit'),
            ({'structured_rows': [valid_row] * 201}, 'row bound'),
        ]
        for change, label in mutations:
            with self.subTest(label=label):
                payload = dict(good, **change)
                with patch('app.domain.drafts.text_extract.subprocess.run',
                           return_value=SimpleNamespace(returncode=0, stdout=json.dumps(payload).encode())):
                    result = extract_clean_document(b'', 'invoice.xlsx', 'application/octet-stream')
                self.assertEqual(result['method'], 'unavailable')
                self.assertEqual(result['text'], '')
        self.assertEqual(validate_structured_rows([valid_row], False), ([valid_row], False))


if __name__ == '__main__':
    unittest.main()
