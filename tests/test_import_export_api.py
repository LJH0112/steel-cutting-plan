import io
import json

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app import RESULTS, app
from steelplan.bom import inspect_bom, parse_bom

client = TestClient(app)
TS_HEADERS = ['Grade', 'PROFILE', 'Length(mm)', "Q'ty", 'Part Mark']
TS_MAPPING = {'material': 0, 'spec': 1, 'length': 2, 'quantity': 3}


def workbook_bytes(wb):
    stream = io.BytesIO()
    wb.save(stream)
    return stream.getvalue()


def excel(rows, title='TS BOM LIST'):
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for row in rows:
        ws.append(row)
    return workbook_bytes(wb)


def test_offset_headers_and_invalid_rows_not_silently_dropped():
    data = excel([['PROJECT BOM'], [], TS_HEADERS, ['SS275', 'H-300', 2000, 3, 'G1'],
                  ['SS275', 'H-300', 1500, 1.5, 'G2']])
    s = inspect_bom(data)['sheets'][0]
    assert s['header_row'] == 3
    assert len(s['mapping']) == 4
    parsed = parse_bom(data, s['name'], s['header_row'], s['mapping'])
    assert parsed['items'] == []
    assert parsed['errors'][0]['row'] == 5


@pytest.mark.parametrize('qty', ['1e999999999', 0, -3, True, 'abc'])
def test_bad_quantities(qty):
    data = excel([TS_HEADERS, ['SS275', 'H-300', 2000, qty, 'G1']])
    assert parse_bom(data, 'TS BOM LIST', 1, TS_MAPPING)['errors']


def test_detected_header_mapping_and_fractional_length():
    data = excel([['meta'], TS_HEADERS, ['SS275', 'H-300', '2,000.125', '2', 'G1']])
    result = client.post('/api/headers', files={'file': ('bom.xlsx', data)},
                         data={'sheet': 'TS BOM LIST', 'header_row': 2})
    assert result.status_code == 200
    assert result.json()['mapping'] == TS_MAPPING
    parsed = parse_bom(data, 'TS BOM LIST', 2, TS_MAPPING)
    assert parsed['items'][0]['length'] == '2000.125'
    assert parsed['items'][0]['quantity'] == 2
    with pytest.raises(ValueError):
        parse_bom(data, 'TS BOM LIST', 2, {**TS_MAPPING, 'spec': 0})


@pytest.mark.parametrize('path', ['/api/inspect', '/api/headers', '/api/preview'])
def test_xlsx_without_ts_bom_list_reports_missing_sheet(path):
    data = excel([['Grade', 'Section', 'Length (mm)', 'Qty'], ['SS275', 'H-300', 2000, 3]], title='TS ASSEM LIST')
    response = client.post(path, files={'file': ('bom.xlsx', data)}, data={
        'sheet': 'TS ASSEM LIST', 'header_row': 1, 'mapping': json.dumps(TS_MAPPING),
    })
    assert response.status_code == 400
    assert response.json()['detail'] == '엑셀 파일에 TS BOM LIST 시트가 반드시 있어야 합니다.'


def test_xlsx_finds_ts_bom_list_after_30_sheets_and_excludes_other_rows():
    wb = Workbook()
    decoy = wb.active
    decoy.title = 'TS ASSEM LIST'
    decoy.append(TS_HEADERS)
    decoy.append(['SS275', 'H-300', 2000, 99, 'DECOY'])
    for index in range(30):
        wb.create_sheet(f'Notes {index + 1}')
    bom = wb.create_sheet('TS BOM LIST')
    bom.append(TS_HEADERS)
    bom.append(['SS275', 'H-300', 2000, 2, 'G1'])
    trailing = wb.create_sheet('BOM')
    trailing.append(TS_HEADERS)
    trailing.append(['SS275', 'H-300', 2000, 99, 'OTHER'])
    files = {'file': ('bom.xlsx', workbook_bytes(wb))}

    response = client.post('/api/inspect', files=files)
    assert response.status_code == 200
    inspected = response.json()
    assert inspected['suggested_sheet'] == 'TS BOM LIST'
    assert [sheet['name'] for sheet in inspected['sheets']] == ['TS BOM LIST']
    assert inspected['excluded_sheets'] == [name for name in wb.sheetnames if name != 'TS BOM LIST']

    sheet = inspected['sheets'][0]
    response = client.post('/api/preview', files=files, data={
        'sheet': sheet['name'], 'header_row': sheet['header_row'], 'mapping': json.dumps(sheet['mapping']),
    })
    assert response.status_code == 200
    assert [(row['title'], row['quantity']) for row in response.json()['items']] == [('G1', 2)]


def test_entire_workflow_sample_import_optimize_exports():
    assert client.get('/').status_code == 200
    assert client.get('/api/health').json() == {'status': 'ok'}
    assert client.get('/fonts/NanumGothic-Regular.ttf').status_code == 200
    sample = client.get('/api/sample').content
    inspected = client.post('/api/inspect', files={'file': ('bom.xlsx', sample)})
    assert inspected.status_code == 200
    s = inspected.json()['sheets'][0]
    response = client.post('/api/preview', files={'file': ('bom.xlsx', sample)},
                           data={'sheet': s['name'], 'header_row': s['header_row'], 'mapping': json.dumps(s['mapping'])})
    assert response.status_code == 200
    preview = response.json()
    assert preview['errors'] == []
    assert len(preview['items']) == 7
    response = client.post('/api/optimize', json={'items': preview['items'], 'kerf': 3, 'time_limit': 5})
    assert response.status_code == 200
    plan = response.json()
    assert plan['summary']['piece_count'] == 48
    assert plan['summary']['bar_count'] == 12
    assert all(p['remnant'] > 30 for p in plan['patterns'])
    xlsx = client.get(f"/api/results/{plan['job_id']}.xlsx")
    assert xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx.content), data_only=False)
    assert wb.sheetnames == ['BK 조합', 'BK 원자재', '거더 조합', '거더 원자재', 'BOM', '계산 설정', '계산 제외 부재', '수량 검증', '발주 비교', '제작 발주 미확정', '승인 후보 기록', '보유 잔재 사용']
    assert next(row[3] for row in wb['거더 원자재'].iter_rows(min_row=2, values_only=True) if row[1] == '합 계') == 12
    assert sum(row[3] for row in wb['BOM'].iter_rows(min_row=2, values_only=True)) == 48
    assert all(row[4] > 30 for row in wb['거더 조합'].iter_rows(min_row=2, values_only=True) if isinstance(row[4], (float, int)))
    pdf = client.get(f"/api/results/{plan['job_id']}.pdf")
    assert pdf.status_code == 200
    assert pdf.content.startswith(b'%PDF-')
    assert b'/FontFile2' in pdf.content  # Korean TTF is embedded, not a reader font dependency.
    assert len(pdf.content) > 15000
    # Simulate expiry without sleeping.
    stamp, cached = RESULTS[plan['job_id']]
    RESULTS[plan['job_id']] = (stamp - 3601, cached)
    assert client.get(f"/api/results/{plan['job_id']}.xlsx").status_code == 404


def test_formula_injection_protection():
    response = client.post('/api/optimize', json={'items': [{'material': '=1+1', 'spec': 'H-300', 'length': 2000, 'quantity': 1}],
                                                 'kerf': 0, 'time_limit': 1})
    assert response.status_code == 200
    wb = load_workbook(io.BytesIO(client.get(f"/api/results/{response.json()['job_id']}.xlsx").content))
    assert wb['거더 원자재']['A5'].data_type == 's'
    assert wb['거더 원자재']['A5'].value.startswith("'")


def test_bad_files_and_bad_request():
    assert client.post('/api/inspect', files={'file': ('bom.xls', b'bad')}).status_code == 400
    assert client.post('/api/inspect', files={'file': ('bom.xlsx', b'bad')}).status_code == 400
    assert client.post('/api/optimize', json={'items': [], 'stock_lengths': [6000]}).status_code == 422
    result = client.post('/api/optimize', json={'items': [{'material': 'A', 'spec': 'B', 'length': 5970, 'quantity': 1}],
                                               'stock_lengths': [6000], 'kerf': 0})
    assert result.status_code == 400
    assert client.get('/api/results/not-found.pdf').status_code == 404
