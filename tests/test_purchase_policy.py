import io
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app import app
from steelplan import settings as settings_module


H_BEAM = 'H300*300*10*15'
SQUARE_PIPE = 'P100*100*4'
C_SECTION = 'C150*75*20*3.2'


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_module, 'SETTINGS_PATH', tmp_path / 'stock_settings.json')
    monkeypatch.delenv('STEELPLAN_ADMIN_PASSWORD', raising=False)
    with TestClient(app, client=('127.0.0.1', 1234)) as local:
        yield local


def part(spec, length, quantity=1):
    return {'material': 'SS275', 'spec': spec, 'length': length, 'quantity': quantity}


def calculate(client, **request):
    response = client.post('/api/optimize', json={'time_limit': 2, **request})
    assert response.status_code == 200, response.json()
    return response.json()


@pytest.mark.parametrize('mode', ['manufacturing', 'legacy'])
@pytest.mark.parametrize(('length', 'nominal', 'remnant'), [
    ('4024', 8000, 0), ('4024.001', 9000, 999.999),
])
def test_h_beam_uses_gross_capacity_including_each_kerf(client, mode, length, nominal, remnant):
    plan = calculate(client, items=[part(H_BEAM, 4000), part(H_BEAM, length)], planning_mode=mode, kerf=3)
    order, = plan['orders']
    pattern, = plan['patterns']

    assert order['stock_length'] == order['total_length'] == nominal
    assert pattern['order_length'] == nominal
    assert pattern['stock_length'] == nominal + 30
    assert pattern['kerf_loss'] == 6
    assert pattern['remnant'] == pytest.approx(remnant)
    assert pattern['parts_length'] == pytest.approx(4000 + float(length))
    assert pattern['stock_length'] == pytest.approx(
        pattern['parts_length'] + pattern['kerf_loss'] + pattern['remnant']
    )
    assert plan['summary']['total_new_stock_length'] == nominal
    assert plan['summary']['total_stock_length'] == nominal + 30


@pytest.mark.parametrize(('length', 'nominal', 'kerf_loss'), [
    ('8030', 8000, 0), ('8030.001', 9000, 3),
])
def test_h_beam_at_full_receipt_length_is_ordered_as_one_bar(client, length, nominal, kerf_loss):
    plan = calculate(client, items=[part(H_BEAM, length)])
    order, = plan['orders']
    pattern, = plan['patterns']
    assert order['stock_length'] == nominal
    assert pattern['stock_length'] == nominal + 30
    assert pattern['kerf_loss'] == kerf_loss
    assert pattern['remnant'] == pytest.approx(nominal + 30 - float(length) - kerf_loss)


def test_h_beam_extra_length_can_be_disabled_in_saved_settings(client):
    initial = client.get('/api/settings').json()
    assert Decimal(initial['h_beam_extra_length']) == 30
    assert [Decimal(v) for v in initial['stock_lengths_by_type']['H빔']] == list(range(8000, 16001, 1000))

    default = calculate(client, items=[part(H_BEAM, 8030)], kerf=0)
    assert default['orders'][0]['stock_length'] == 8000
    assert default['patterns'][0]['remnant'] == 0

    invalid = client.put('/api/settings', json={**initial, 'h_beam_extra_length': -1})
    assert invalid.status_code == 422
    saved = client.put('/api/settings', json={**initial, 'h_beam_extra_length': 0})
    assert saved.status_code == 200
    assert settings_module.load_settings().h_beam_extra_length == 0

    exact = calculate(client, items=[part(H_BEAM, 7997)], kerf=3)
    assert exact['orders'][0]['stock_length'] == exact['patterns'][0]['stock_length'] == 8000
    assert exact['patterns'][0]['remnant'] == 0
    overflowing = calculate(client, items=[part(H_BEAM, '7997.001')], kerf=3)
    assert overflowing['orders'][0]['stock_length'] == overflowing['patterns'][0]['stock_length'] == 9000


def test_h_beam_optimization_compares_nominal_purchase_lengths(client):
    settings = client.get('/api/settings').json()
    assert client.put('/api/settings', json={**settings, 'h_beam_extra_length': 1000}).status_code == 200

    # Equal 32m receipt totals can have different nominal purchase lengths.
    plan = calculate(client, items=[part(H_BEAM, length) for length in (7250, 8750, 7280, 3250, 4030)])
    assert plan['summary']['bar_count'] == 3
    assert plan['summary']['total_new_stock_length'] == 29000
    assert plan['summary']['total_stock_length'] == 32000


def test_other_materials_keep_existing_order_lengths_and_strict_remainders(client):
    config = client.get('/api/settings').json()['stock_lengths_by_type']
    assert {kind: [Decimal(v) for v in config[kind]] for kind in ('잔넬', '앵글', '환봉', 'T바')} == {
        '잔넬': [10000], '앵글': [10000], '환봉': [6000, 8000], 'T바': [],
    }
    plan = calculate(client, items=[part('[125*65*6*8', 4900), part('L65*65*5', 2000), part('D19', 2000)])
    assert {row['material_type']: row['stock_length'] for row in plan['orders']} == {
        '잔넬': 10000, '앵글': 10000, '환봉': 6000,
    }
    assert all(row['remnant'] > 30 for row in plan['patterns'])


def synthetic_bom_file():
    workbook = Workbook()
    decoy = workbook.active
    decoy.title = 'TS ASSEM LIST'
    headers = ['Ass Mark', 'Part Mark', 'Profile', 'Length(mm)', "Q'ty", 'Unit', 'Grade']
    decoy.append(headers)
    decoy.append(['A0', 'IGNORED', SQUARE_PIPE, 6184, 99, 'EA', 'SS275'])
    source = workbook.create_sheet(' \u200bts\u00a0bom list ')
    source.append(['Synthetic purchase policy regression'])
    for _ in range(3):
        source.append([])
    source.append(headers)
    for row in [
        ('A1', 'P-1', SQUARE_PIPE, 6184, 2, 'EA', 'SS275'),
        ('A2', 'P-2', SQUARE_PIPE, 6184, 3, 'EA', 'SS275'),
        ('A3', 'P-3', SQUARE_PIPE, 6185, 1, 'EA', 'SS275'),
        ('A4', 'P-4', SQUARE_PIPE, 6184, 1, 'EA', 'SM355'),
        ('B1', 'WBK1', SQUARE_PIPE, 6184, 1, 'EA', 'SS275'),
        ('C1', 'C-1', C_SECTION, 10895, 2, 'EA', 'SS275'),
        ('C2', 'C-2', C_SECTION, 10895, 1, 'EA', 'SS275'),
        ('C2', None, C_SECTION, 10895, 99, 'EA', None),
        ('H1', 'H-1', H_BEAM, 4000, 1, 'EA', 'SS275'),
        ('H2', 'H-2', H_BEAM, 4024, 1, 'EA', 'SS275'),
    ]:
        source.append(row)
    stream = io.BytesIO()
    workbook.save(stream)
    return {'file': ('synthetic-purchase-policy.xlsx', stream.getvalue())}


@pytest.mark.parametrize('mode', ['manufacturing', 'legacy'])
def test_direct_orders_aggregate_exact_lengths_and_preserve_bk_and_report_forms(client, mode):
    files = synthetic_bom_file()
    response = client.post('/api/inspect', files=files)
    assert response.status_code == 200
    sheet, = response.json()['sheets']
    assert (sheet['name'], sheet['header_row']) == ('TS BOM LIST', 5)
    response = client.post('/api/preview', files=files, data={
        'sheet': sheet['name'], 'header_row': sheet['header_row'], 'mapping': json.dumps(sheet['mapping']),
        'planning_mode': mode,
    })
    assert response.status_code == 200
    preview = response.json()
    assert preview['errors'] == preview['issues'] == []
    assert not preview.get('candidate_reviews') and not preview.get('splice_candidates')
    assert {e['code'] for e in preview['import_audit']['exclusions']} == {'ASSEMBLY_SUMMARY', 'SHEET_NOT_SELECTED'}

    plan = calculate(client, items=preview['items'], import_audit=preview['import_audit'], planning_mode=mode,
                     remnant_inventory=[{'id': 'R1', 'material': 'SS275', 'spec': C_SECTION, 'length': 12000,
                                         'quantity': 3, 'confirmed': True}])
    expected = {
        ('GENERAL', 'SS275', SQUARE_PIPE, 6184): 5,
        ('GENERAL', 'SS275', SQUARE_PIPE, 6185): 1,
        ('GENERAL', 'SM355', SQUARE_PIPE, 6184): 1,
        ('BK', 'SS275', SQUARE_PIPE, 6184): 1,
        ('GENERAL', 'SS275', C_SECTION, 10895): 3,
        ('GENERAL', 'SS275', H_BEAM, 8000): 1,
    }
    assert {(o['cutting_group'], o['material'], o['spec'], o['stock_length']): o['quantity']
            for o in plan['orders']} == expected
    assert len(plan['orders']) == len(expected)
    nominal = sum(key[-1] * quantity for key, quantity in expected.items())
    assert plan['summary']['total_new_stock_length'] == nominal
    assert plan['summary']['total_stock_length'] == nominal + 30
    assert plan['summary']['total_parts_length'] == nominal + 24
    assert plan['summary']['total_cut_length'] == 8024
    assert plan['summary']['total_kerf_loss'] == 6
    assert plan['summary']['total_remnant'] == 0
    assert not plan.get('pending') and not plan.get('splices') and not plan.get('inventory_usage')
    for pattern in plan['patterns']:
        if pattern['spec'] in (SQUARE_PIPE, C_SECTION):
            assert pattern['direct_order']
            assert pattern['cuts'] == [{'length': pattern['stock_length'], 'quantity': 1}]
            assert pattern['kerf_loss'] == pattern['remnant'] == 0

    exported = client.get(f"/api/results/{plan['job_id']}.xlsx")
    assert exported.status_code == 200
    workbook = load_workbook(io.BytesIO(exported.content))
    assert workbook.sheetnames[:4] == ['BK 조합', 'BK 원자재', '거더 조합', '거더 원자재']
    raw_rows = list(workbook['거더 원자재'].iter_rows(min_row=5, values_only=True))
    assert (8000, 1) in [(row[2], row[3]) for row in raw_rows]
    assert (10895, 3) in [(row[2], row[3]) for row in raw_rows]
    assert (nominal - 6184, 11) in [(row[2], row[3]) for row in raw_rows]
    assert any(isinstance(row[0], str) and f'발주 총길이 {nominal - 6184}mm' in row[0]
               and '실제 절단 총길이 8024mm' in row[0] for row in raw_rows)
    combination_rows = list(workbook['거더 조합'].iter_rows(min_row=5, values_only=True))
    h_beam = next(row for row in combination_rows if row[1] == 8000)
    assert (h_beam[3], h_beam[4]) == (8024, 0)
    bk = next(row for row in workbook['BK 조합'].iter_rows(min_row=5, values_only=True) if row[10] == 'B1_WBK1')
    assert (bk[1], bk[3], bk[6], bk[8]) == (6184, 6184, 6184, 1)
