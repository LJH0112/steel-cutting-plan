import io
import os
from decimal import Decimal
from pathlib import Path

import pytest
import xlrd
from openpyxl import load_workbook

from steelplan.bom import inspect_bom
from steelplan.materials import TS_BOM_MATERIAL_TYPES, classify_material
from steelplan.models import millimeters
from steelplan.ts_bom import SHEET, sheet_key


def source_members(rows, header):
    columns = header['source_columns']
    members = {}
    for row_number, row in enumerate(rows, header['header_row'] + 1):
        values = {field: '' if row[column] is None else str(row[column]).strip()
                  for field, column in columns.items()}
        spec = values['spec']
        if not values['title'] or classify_material(spec) not in TS_BOM_MATERIAL_TYPES:
            continue
        members[row_number] = {
            'title': values['title'], 'assembly_mark': values.get('assembly_mark', ''),
            'spec': spec, 'material': values['material'], 'length': millimeters(values['length']),
            'quantity': int(Decimal(values['quantity'])),
        }
    return members


@pytest.fixture
def customer_bom():
    filename = os.environ.get('STEELPLAN_REAL_BOM')
    if not filename:
        pytest.skip('Set STEELPLAN_REAL_BOM to a locally supplied customer XLS or XLSX.')
    path = Path(filename)
    data = path.read_bytes()
    header, = inspect_bom(data)['sheets']
    if data.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):
        with xlrd.open_workbook(file_contents=data, on_demand=True) as book:
            name, = (name for name in book.sheet_names() if sheet_key(name) == sheet_key(SHEET))
            sheet = book.sheet_by_name(name)
            rows = (sheet.row_values(n) for n in range(header['header_row'], sheet.nrows))
            members = source_members(rows, header)
    else:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            name, = (name for name in book.sheetnames if sheet_key(name) == sheet_key(SHEET))
            rows = book[name].iter_rows(min_row=header['header_row'] + 1,
                                        max_col=max(header['source_columns'].values()) + 1, values_only=True)
            members = source_members(rows, header)
        finally:
            book.close()
    return path.name, data, members
