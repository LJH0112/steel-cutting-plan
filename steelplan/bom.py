"""Bounded XLS/XLSX import for TS BOM LIST."""
import io
import zipfile

from openpyxl import load_workbook
import xlrd

from .ts_bom import inspect_ts_bom, locked_headers, parse_ts_bom

MAX_UPLOAD = 10 * 1024 * 1024
FIELDS = ('material', 'spec', 'length', 'quantity')


def workbook(data):
    if len(data) > MAX_UPLOAD:
        raise ValueError('엑셀 파일은 10MB 이하만 업로드할 수 있습니다.')
    try:
        if data.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):
            return XlsWorkbook(xlrd.open_workbook(file_contents=data, on_demand=True))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 50 * 1024 * 1024:
                raise ValueError('압축 해제 크기가 너무 큰 엑셀 파일입니다.')
        return load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, OSError, xlrd.XLRDError) as exc:
        raise ValueError('올바른 .xls 또는 .xlsx 파일을 업로드해 주세요.') from exc


class XlsWorksheet:
    def __init__(self, sheet):
        self.sheet = sheet
        self.title = sheet.name
        self.max_row = sheet.nrows

    def iter_rows(self, min_row=1, max_row=None, max_col=100, values_only=True):
        for row in range(min_row - 1, min(max_row or self.max_row, self.max_row)):
            cells = self.sheet.row(row)
            yield tuple(None if col >= len(cells) or cells[col].ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK)
                        else bool(cells[col].value) if cells[col].ctype == xlrd.XL_CELL_BOOLEAN
                        else xlrd.error_text_from_code.get(cells[col].value, '#ERROR!') if cells[col].ctype == xlrd.XL_CELL_ERROR
                        else cells[col].value for col in range(max_col))


class XlsWorkbook:
    def __init__(self, book):
        self.book = book
        self.sheetnames = book.sheet_names()

    def __getitem__(self, name):
        return XlsWorksheet(self.book.sheet_by_name(name))

    def close(self):
        self.book.release_resources()


def inspect_bom(data):
    wb = workbook(data)
    try:
        return inspect_ts_bom(wb)
    finally:
        wb.close()


def read_headers(data, sheet, header_row):
    if not 1 <= header_row <= 100:
        raise ValueError('헤더 행은 1~100 사이로 설정해 주세요.')
    wb = workbook(data)
    try:
        return locked_headers(wb, sheet, header_row)
    finally:
        wb.close()


def parse_bom(data, sheet, header_row, mapping):
    if set(mapping) != set(FIELDS) or len(set(mapping.values())) != 4:
        raise ValueError('재질·규격·길이·수량에 서로 다른 열을 지정해 주세요.')
    if any(type(v) is not int or not 0 <= v < 100 for v in mapping.values()):
        raise ValueError('열 번호가 올바르지 않습니다.')
    if not 1 <= header_row <= 100:
        raise ValueError('헤더 행은 1~100 사이로 설정해 주세요.')
    wb = workbook(data)
    try:
        return parse_ts_bom(wb, data, sheet, header_row, mapping)
    finally:
        wb.close()
