"""Print the shared report tables without changing the calculation engine."""
import io
import zipfile
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.page import PageMargins
from openpyxl.utils import get_column_letter
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from .reports import (MATERIAL_COLUMNS, COMBINATION_COLUMNS, MATERIAL_WIDTHS, COMBINATION_WIDTHS,
                      REPORT_ROW_HEIGHT, REPORT_HEADER_HEIGHT, REPORT_FONT_SIZE, REPORT_PAGE_MARGIN,
                      build_report, combination_rows)
from .ts_bom import SHEET

ROOT = Path(__file__).resolve().parent.parent
FONT = 'NanumGothic'
pdfmetrics.registerFont(TTFont(FONT, str(ROOT / 'assets/fonts/NanumGothic-Regular.ttf')))


def safe_cell(value):
    if isinstance(value, str) and value.startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def paper(value):
    if value not in ('A4', 'A3'):
        raise ValueError('인쇄 용지는 A4 또는 A3를 선택해 주세요.')
    return value


def excel_widths(ratios, paper_size, orientation):
    # Excel's default Calibri 11 column unit is seven pixels plus five pixels
    # padding. Preserve the same relative widths as the browser and PDF.
    size = A3 if paper_size == 'A3' else A4
    if orientation == 'landscape':
        size = landscape(size)
    # Match the PDF's printable width so fit-to-page does not shrink the fixed
    # row heights and font. Leave one point for rounding and the outer rules.
    pixels = (size[0] - 2 * REPORT_PAGE_MARGIN - 1) * 4 / 3
    return [round((pixels * v / sum(ratios) - 5) / 7, 3) for v in ratios]


def report_cell(cell, *, horizontal=None):
    cell.font = Font(name='맑은 고딕', size=REPORT_FONT_SIZE)
    cell.alignment = Alignment(horizontal=horizontal or ('right' if isinstance(cell.value, (float, int)) else 'left'),
                               vertical='center', wrap_text=False, shrink_to_fit=True)
    if isinstance(cell.value, (float, int)):
        cell.number_format = '#,##0.###'


def styled_sheet(wb, title, headers, rows, widths, paper_size='A4', orientation='portrait', report_title=None, metadata=None):
    ws = wb.create_sheet(title)
    if report_title:
        ws.page_margins = PageMargins(left=REPORT_PAGE_MARGIN/72, right=REPORT_PAGE_MARGIN/72,
                                      top=REPORT_PAGE_MARGIN/72, bottom=REPORT_PAGE_MARGIN/72,
                                      header=0, footer=14/72)
        meta = metadata or {}
        ws.append([report_title]); ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
        ws.append(['[공 사 명] ' + meta.get('project_name', '')]); ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(headers)-2)
        ws.cell(2,len(headers)-1,'[날 짜] ' + meta.get('report_date','')); ws.merge_cells(start_row=2, start_column=len(headers)-1, end_row=2, end_column=len(headers))
        ws.append(['[공사구분] ' + meta.get('project_section', '')]); ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=len(headers))
    ws.append(headers)
    header_row = ws.max_row
    for row in rows:
        ws.append([safe_cell(v) for v in row])
    ws.freeze_panes = f'A{header_row+1}'
    ws.sheet_view.showGridLines = False
    ws.auto_filter.ref = f'A{header_row}:{ws.cell(ws.max_row,len(headers)).coordinate}'
    ws.print_title_rows = f'1:{header_row}'
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    if orientation not in ('portrait','landscape'):
        raise ValueError('인쇄 방향은 portrait 또는 landscape여야 합니다.')
    ws.page_setup.orientation = orientation
    ws.page_setup.paperSize = ws.PAPERSIZE_A3 if paper(paper_size) == 'A3' else ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.oddFooter.left.text = '[파 일 명] ' + (metadata or {}).get('source_filename', '').replace('&','&&')
    ws.oddFooter.right.text = '&P / &N'
    ws.oddFooter.center.text = 'STEELPLAN'
    ws.oddFooter.center.size = 9
    for row in ws:
        for c in row:
            c.font = Font(name='맑은 고딕', size=10)
            c.alignment = Alignment(vertical='center', wrap_text=True)
            if isinstance(c.value, (float, int)):
                c.number_format = '#,##0.###'
    for cell in ws[header_row]:
        cell.font = Font(name='맑은 고딕', bold=False, color='000000')
        cell.fill = PatternFill('solid', fgColor='FFFF00')
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = Border(top=Side(style='thin'),bottom=Side(style='thin'),left=Side(style='thin'),right=Side(style='thin'))
    for row in ws.iter_rows(min_row=header_row+1):
        for c in row:
            c.border=Border(left=Side(style='hair'),right=Side(style='hair'))
    ws.row_dimensions[header_row].height=24
    if report_title:
        ws.cell(1,1).font=Font(name='맑은 고딕',size=20)
        ws.cell(1,1).alignment=Alignment(horizontal='center')
        ws.row_dimensions[1].height=38
        ws.row_dimensions[2].height=22
        ws.row_dimensions[3].height=22
        ws.row_dimensions[header_row].height = REPORT_HEADER_HEIGHT
        for row in ws.iter_rows(min_row=header_row + 1):
            ws.row_dimensions[row[0].row].height = REPORT_ROW_HEIGHT
            for cell in row:
                report_cell(cell)
        for cell in ws[header_row]:
            cell.font = Font(name='맑은 고딕', size=REPORT_FONT_SIZE)
    if not report_title: ws.row_dimensions[1].height = 26
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    return ws


def summary_text(plan, report):
    s = plan['summary']
    physical = report['output_piece_count']
    lengths = (f"발주 총길이 {s.get('total_new_stock_length', s['total_stock_length']):g}mm | "
               f"실제 절단 총길이 {s.get('total_cut_length', s['total_parts_length']):g}mm")
    if plan.get('manufacturing'):
        return (f"확정 신규발주 {s['bar_count']}본 | {lengths} | 총 로스율 {s['loss_rate']}% | "
            f"BOM {s['input_piece_count']}개 = 제작 확정 {s['piece_count']}개 + 미확정 {s['pending_piece_count']}개 | 제작 절편 {physical}개")
    text = (f"발주 {s['bar_count']}본 | {lengths} | 총 로스율 {s['loss_rate']}% | "
            f"BOM 완성 부재 {s.get('input_piece_count', s['piece_count'])}개 = "
            f"계산 {s['piece_count']}개 + 제외 {s.get('excluded_piece_count', 0)}개 | 제작 절편 {physical}개")
    if plan.get('splices'):
        text += ' | ' + ('검토 필요 · 제작 확정 아님' if plan['splice_summary']['review_required'] else '이음 상세 사용자 승인 입력됨')
    return text


def notes_text(plan):
    basis = {'unspecified': '미지정(공란)', 'row_total': 'WEIGHT.KG 행 전체 중량', 'per_piece': 'WEIGHT.KG 개당 중량'}[plan['settings'].get('weight_basis', 'unspecified')]
    extra = plan['settings'].get('h_beam_extra_length')
    h_beam = (f'신규 H빔 사용 가능 길이는 발주 길이 + {float(extra):g}mm. '
              '제작 전 실제 입고 길이와 면삭 여유 확인. 각파이프·C형강은 BOM 길이로 직접 발주. ' if extra is not None else '')
    return ("원자재 길이는 발주 기준 길이이며 소계·합계는 발주 총길이. 원자재의 조합길이·중량·잔철·사용율은 규격 소계에 표시. "
            "실제 절단 총길이는 가공한 부재 길이의 합. 사용율=부재 길이/사용 가능 길이×100. "
            + h_beam +
            f"원자재 중량은 단위중량 미제공으로 공란. 조합중량 해석은 {basis}. 누락·오류가 있으면 소계도 공란. "
            "조합의 원자재는 발주 기준 길이 또는 보유 잔재의 실측 길이. 조합길이·잔철은 1본 기준. "
            "길이·등분은 같은 길이의 부재 행에 공통 적용하며 "
            "같은 길이의 총수량 합계=등분×원자재 수량. 비고는 Ass Mark_Part Mark, 수량은 총수량 열에 표시. "
            + ('원자재 리스트는 확정 신규발주만 집계. 조합에는 확인 재고도 포함하며 재고 ID는 별도 추적. '
               '총 로스율=(사용 가능 총길이-확정 완성길이)/사용 가능 총길이×100. 날 손실·이음 여유·사용 후 잔재 포함. '
               '비교안별 확정/미확정 수량 함께 확인.' if plan.get('manufacturing') else ''))


def partition_view(plan, partition):
    report=plan.get('report') or build_report(plan)
    label='BK' if partition=='BK' else '거더'
    stats=next((r for r in report['cutting_group_summaries'] if r['cutting_group']==partition),{})
    view={**report,**report['partition_reports'][partition],'has_bk':False}
    view['output_piece_count']=sum(c['total_quantity'] for g in view['combination_groups'] for p in g['patterns'] for c in p['cuts'])
    selected={**plan,'report':view,'summary':{**plan['summary'],
        'bar_count':stats.get('bar_count',0),'total_new_stock_length':stats.get('new_stock_length',0),
        'total_stock_length':stats.get('stock_length',0),'total_parts_length':stats.get('combined_length',0),
        'total_cut_length':stats.get('cut_length',stats.get('combined_length',0)),
        'loss_rate':stats.get('loss_rate',0),
        'input_piece_count':stats.get('required_quantity',0),'piece_count':stats.get('confirmed_quantity',0),
        'pending_piece_count':stats.get('pending_quantity',0),'excluded_piece_count':stats.get('excluded_quantity',0)}}
    meta={**plan.get('report_metadata',{})}
    meta['project_section']=' / '.join(v for v in (meta.get('project_section',''),label) if v)
    selected['report_metadata']=meta
    selected['pending']=[r for r in plan.get('pending',[]) if r.get('cutting_group','GENERAL')==partition]
    return selected,view


def _write_form_sheets(wb, plan, report, paper_size, orientation, material_title, combo_title):
    meta = plan.get('report_metadata', {})
    ws = styled_sheet(wb, material_title, [label for _, label in MATERIAL_COLUMNS],
                      [[row[key] for key, _ in MATERIAL_COLUMNS] for row in report['material_display_rows']],
                      excel_widths(MATERIAL_WIDTHS, paper_size, orientation), paper_size, orientation, '원자재 물량 집계표', meta)
    for index, row in enumerate(report['material_display_rows'], 5):
        if row['kind'] != 'detail':
            for cell in ws[index]:
                cell.font = Font(name='맑은 고딕', bold=True, size=REPORT_FONT_SIZE)
                cell.fill = PatternFill('solid', fgColor='FFFF00')
                cell.border = Border(top=Side(style='thin'), bottom=Side(style='thin'), left=Side(style='thin'), right=Side(style='thin'))
            if row['kind']=='section_header':
                ws.merge_cells(start_row=index,start_column=1,end_row=index,end_column=10)
                report_cell(ws.cell(index,1),horizontal='left')
            else:
                report_cell(ws.cell(index, 2), horizontal='center')
    ws.append([summary_text(plan, report)])
    ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=10)
    ws.row_dimensions[ws.max_row].height = 32
    ws.cell(ws.max_row, 1).alignment = Alignment(wrap_text=True)
    ws.append([notes_text(plan)])
    ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=10)
    ws.row_dimensions[ws.max_row].height = 45
    ws.cell(ws.max_row, 1).alignment = Alignment(wrap_text=True)
    combo = styled_sheet(wb, combo_title, [label for _, label in COMBINATION_COLUMNS], [],
                         excel_widths(COMBINATION_WIDTHS, paper_size, orientation), paper_size, orientation, '조합 리스트', meta)
    previous_partition=None
    for group in report['combination_groups']:
        if report['has_bk'] and group['cutting_group']!=previous_partition:
            combo.append(['BK 전용 구역' if group['cutting_group']=='BK' else '일반 부재'])
            section_row=combo.max_row
            combo.merge_cells(start_row=section_row,start_column=1,end_row=section_row,end_column=11)
            combo.row_dimensions[section_row].height=REPORT_ROW_HEIGHT
            report_cell(combo.cell(section_row,1))
            for cell in combo[section_row]:cell.fill=PatternFill('solid',fgColor='FFFF00')
            previous_partition=group['cutting_group']
        sources=' / '.join(f"{p['number']}={p['inventory_id']}" for p in group['patterns'] if p.get('inventory_id'))
        approved=', '.join(str(p['number']) for p in group['patterns'] if p.get('approval_id'))
        direct='   [BOM 길이 직접 발주]' if any(p.get('direct_order') for p in group['patterns']) else ''
        pending=f"   [미확정] {group['pending_quantity']}개" if group.get('pending_quantity') else ''
        combo.append([f"[재질] {group['material']}   [규격] {group['spec']}   [단위중량]"+direct+('   [재고 패턴] '+sources if sources else '')+('   [승인 패턴] '+approved if approved else '')+pending])
        group_row = combo.max_row
        combo.merge_cells(start_row=group_row, start_column=1, end_row=group_row, end_column=11)
        combo.cell(group_row, 1).fill = PatternFill('solid', fgColor='FFFFFF')
        combo.cell(group_row, 1).font = Font(name='맑은 고딕', bold=True)
        combo.row_dimensions[group_row].height = REPORT_ROW_HEIGHT
        report_cell(combo.cell(group_row, 1))
        for pattern in group['patterns']:
            start = combo.max_row + 1
            printed = list(combination_rows(pattern))
            for row in printed:
                combo.append([safe_cell(row[key]) for key, _ in COMBINATION_COLUMNS])
            end = combo.max_row
            for col in range(1, 7):
                if end > start:
                    combo.merge_cells(start_row=start, start_column=col, end_row=end, end_column=col)
            for offset, row in enumerate(printed):
                if row['length_rowspan'] > 1:
                    for col in (7, 8):
                        combo.merge_cells(start_row=start+offset, start_column=col,
                                          end_row=start+offset+row['length_rowspan']-1, end_column=col)
            for row in combo.iter_rows(min_row=start, max_row=end):
                for cell in row:
                    report_cell(cell)
                    cell.border = Border(left=Side(style='thin'),right=Side(style='thin'))
                combo.row_dimensions[row[0].row].height = REPORT_ROW_HEIGHT
            for cell in combo[end]:
                cell.border=Border(left=Side(style='thin'),right=Side(style='thin'),bottom=Side(style='thin'))
        combo.append([safe_cell(group['total'][key]) for key,_ in COMBINATION_COLUMNS])
        combo.row_dimensions[combo.max_row].height = REPORT_ROW_HEIGHT
        for cell in combo[combo.max_row]:
            report_cell(cell)
            cell.fill=PatternFill('solid',fgColor='FFFF00')
            cell.border=Border(top=Side(style='thin'),bottom=Side(style='thin'),left=Side(style='thin'),right=Side(style='thin'))
    combo.auto_filter.ref = f'A4:K{combo.max_row}'
    combo.append([summary_text(plan, report)])
    combo.merge_cells(start_row=combo.max_row, start_column=1, end_row=combo.max_row, end_column=len(COMBINATION_COLUMNS))
    combo.row_dimensions[combo.max_row].height = 32
    combo.cell(combo.max_row, 1).alignment = Alignment(wrap_text=True)
    return ws,combo


def export_xlsx(plan, paper_size='A4', orientation='portrait', layout='combined'):
    paper(paper_size)
    report = plan.get('report') or build_report(plan)
    wb = Workbook(); wb.remove(wb.active)
    if layout not in ('combined','split'):
        raise ValueError('출력 구성이 올바르지 않습니다.')
    if layout=='combined':
        _write_form_sheets(wb,plan,report,paper_size,orientation,'원자재 리스트','조합 리스트')
    else:
        for partition,label in [('BK','BK'),('GENERAL','거더')]:
            selected,view=partition_view(plan,partition)
            _write_form_sheets(wb,selected,view,paper_size,orientation,label+' 원자재',label+' 조합')
        wb._sheets=[wb[name] for name in ['BK 조합','BK 원자재','거더 조합','거더 원자재']]
    styled_sheet(wb, 'BOM', ['재질', '규격', '길이 (mm)', '수량', '자재 종류', '원본 행', '부재 번호 (TITLE)',
                            '부재 분류 (ITEM)', 'WEIGHT.KG', 'PAINT.M', '계산 여부'],
                 [[i['material'], i['spec'], float(i['length']), i['quantity'], i.get('material_type', ''),
                   i.get('source_row'), i.get('title', ''), i.get('item_class', ''), i.get('weight', ''),
                   i.get('paint_area', ''), ('부분 확정·미확정' if i.get('confirmed_quantity') else '미확정') if i.get('pending_quantity') else '포함' if i.get('included', True) else '제외'] for i in plan['bom']],
                 [18, 32, 18, 12, 18, 12, 24, 24, 18, 18, 15], paper_size)
    cfg = plan['settings']
    settings = [['요약', summary_text(plan, report)], ['설명', notes_text(plan)],
                ['절단날 손실 (mm/개)', cfg['kerf']],
                ['계산 상태', '최적해 증명' if plan['summary']['optimal'] else '실행 가능 계획 / 최적해 미확정'],
                ['인쇄 용지', paper_size + (' 세로' if orientation=='portrait' else ' 가로')]]
    extra = cfg.get('h_beam_extra_length')
    if extra is not None:
        settings.extend([['신규 H빔 가산 길이 (mm)', float(extra)],
                         ['절단 후 잔재', '신규 H빔은 0mm부터 허용. 기타 절단의 30mm 이하는 개별 승인.']])
    else:
        settings.append(['절단 후 잔재', '기본 30mm 초과. 승인된 이음의 통재는 무절단.'])
    for kind, values in cfg.get('stock_lengths_by_type', {}).items():
        setting = ', '.join(f'{v:g}' for v in values)
        if not values:
            setting = 'BOM 길이 직접 발주' if kind in ('각파이프', 'C형강') else '미설정 · 관리자 입력 필요'
        settings.append([kind + ' 발주 길이', setting])
    settings.extend([f"{r['material']} / {r['spec']}", r['detail']] for r in plan['statuses'])
    if plan.get('splices'):
        settings.extend([['이음 제작 여유 (mm/이음)', cfg['splice_allowance']],
                         ['재사용 잔재 최소 길이 (mm)', cfg['reusable_remnant_min']],
                         ['이음 여유 합계 (mm)', plan['summary']['total_splice_allowance']],
                         ['이음 여유 포함 순 로스율 (%)', plan['summary']['net_loss_rate']]])
    styled_sheet(wb, '계산 설정', ['항목', '값'], settings, [38, 130], paper_size)
    styled_sheet(wb, '계산 제외 부재', ['원본 행', '부재 번호', '자재 종류', '재질', '규격', '길이 (mm)', '수량', '허용 발주 길이 (mm)', '제외 원인'],
                 [[e['row'], e['title'], e['material_type'], e['material'], e['spec'], float(e['length']), e['quantity'],
                   ', '.join(f'{v:g}' for v in e['allowed_lengths']), e['display_reason']] for e in report['excluded']],
                 [12, 24, 18, 18, 32, 20, 12, 45, 65], paper_size)
    if plan.get('splices'):
        styled_sheet(wb, '이음 제작 검토', ['원본 행', '부재 번호', '재질', '규격', '완성 길이', '수량', '본재 길이',
                       '통재 본수/부재', '연결재 길이', '이음 수/부재', '여유/이음', '상태'],
                     [[a.get(k) for k in ('row', 'title', 'material', 'spec', 'finished_length', 'quantity', 'base_length',
                        'whole_bars_per_part', 'connector_length', 'joint_count', 'allowance_per_joint', 'status')]
                      for a in plan['splices']], [12, 22, 18, 32, 18, 12, 18, 18, 18, 18, 18, 22], paper_size)
        styled_sheet(wb, '잔재 재사용', ['원본 행', '부재 번호', '재질', '규격', '연결재 길이', '수량', '원자재 패턴', '사용 전 잔재', '사용 후 잔재'],
                     [[a.get(k) for k in ('row', 'title', 'material', 'spec', 'length', 'quantity', 'pattern_id', 'before', 'after')]
                      for a in plan['remnant_reuse']], [12, 22, 18, 32, 20, 12, 20, 20, 20], paper_size)
    styled_sheet(wb, '수량 검증', ['원본 행','부재 번호','재질','규격','BOM 수량','계획 완성 수량','제외 수량','제작 절편 수량','판정','미확정 수량'],
        [[r[k] for k in ('row','title','material','spec','required_quantity','planned_quantity','excluded_quantity','component_quantity','status','pending_quantity')]
         for r in report['reconciliation']], [12,24,18,32,16,18,16,18,22,18], paper_size, orientation)
    if plan.get('import_audit'):
        styled_sheet(wb, 'Part Mark 수량 검증', ['Part Mark','재질','PROFILE','필요 수량','계획 총수량','계산 예외 수량','판정','미확정 수량'],
            [[r[k] for k in ('title','material','spec','required_quantity','planned_quantity','excluded_quantity','status','pending_quantity')]
             for r in report['part_mark_reconciliation']], [24,18,32,18,18,18,32,18], paper_size, orientation)
        styled_sheet(wb, '가져오기 제외', ['시트','원본 행','Ass Mark','Part Mark','재질','PROFILE','길이','수량','구분','제외 사유'],
            [[e[k] for k in ('sheet','row','assembly_mark','title','material','spec','length','quantity','code','reason')]
             for e in report['import_exclusions']], [22,12,18,22,18,32,16,12,32,65], paper_size, orientation)
        styled_sheet(wb, '원본 셀 추적', ['시트','원본 행','Ass Mark (원본)','Part Mark (원본)','Grade (원본)','PROFILE (원본)','Length(mm) (원본)',"Q'ty (원본)",'계산 여부'],
            [[i.get('source_sheet',''), i.get('source_row'),
              *[i.get('source_cells',{}).get(k,'') for k in ('assembly_mark','title','material','spec','length','quantity')],
              '미확정 있음' if i.get('pending_quantity') else '포함' if i.get('included',True) else '계산 예외'] for i in plan['bom']],
            [22,12,22,24,20,32,22,18,18], paper_size, orientation)
        audit = plan['import_audit']
        cfg_sheet = wb['계산 설정']
        cfg_sheet.append(['가져오기 시트', audit['sheet']])
        cfg_sheet.append(['원본 파일 SHA-256', audit['source_sha256']])
        cfg_sheet.append(['원본 열', ', '.join(audit['columns'].values())])
    if plan.get('manufacturing'):
        styled_sheet(wb,'발주 비교',['구분','신규 발주 본수','신규 발주 총길이','잔재 투입길이','잔재 절단 사용량','총 로스율 %','제작 확정 수량','미확정 수량','최대 사용 길이','최적성'],
            [[r['label'],r['bar_count'],r['total_new_stock_length'],r['inventory_input_length'],r['inventory_used_length'],r['loss_rate'],r['confirmed_quantity'],r['pending_quantity'],r['max_stock_length'],
              '조건 내 최적해' if r['optimal'] else '최적해 미확정'] for r in plan['comparison']], [38,18,24,22,22,18,22,18,22,24],paper_size,orientation)
        styled_sheet(wb,'제작 발주 미확정',['원본 행','Ass Mark','Part Mark','재질','규격','절단 길이','미확정 수량','사유'],
            [[r[k] for k in ('row','assembly_mark','title','material','spec','length','quantity','reason')] for r in plan['pending']],
            [12,20,24,18,32,18,18,70],paper_size,orientation)
        styled_sheet(wb,'승인 후보 기록',['후보 ID','종류','재질','규격','대상 수량','신규 본재/원자재 길이','연결재 길이','잔철','재고 ID','재고 확인','적용 승인','사유'],
            [[c['id'],c['kind'],c['material'],c['spec'],c['quantity'],c.get('base_length',c.get('stock_length')),c.get('connector_length'),c.get('remnant'),
              c.get('inventory_id',''),'확인' if c.get('inventory_confirmed') else '', '승인 적용' if c['id'] in plan['manufacturing']['approved_candidate_ids'] else '미적용',c['reason']]
             for c in plan['manufacturing']['candidates']], [70,30,18,32,18,24,20,18,24,18,22,65],paper_size,orientation)
        used={r['id']:r for r in plan['inventory_usage']}
        ledger=[{**stock,'used_quantity':0,'remaining_quantity':stock['quantity'],'input_length':0,'used_length':0,'remnant':0,
                 **used.get(stock['id'],{})} for stock in plan['manufacturing']['inventory']]
        styled_sheet(wb,'보유 잔재 사용',['재고 ID','재질','규격','투입 원본 길이','사용 본수','미사용 본수','투입 총길이','절단 사용량','사용 후 잔재','보유 확인'],
            [[r[k] for k in ('id','material','spec','length','used_quantity','remaining_quantity','input_length','used_length','remnant')]+['확인' if r['confirmed'] else '미확인 · 미사용'] for r in ledger],
            [24,18,32,22,18,18,22,22,22,18],paper_size,orientation)
        wb['계산 설정'].append(['운송 원자재 길이 상한',plan['manufacturing']['transport_max_length'] or '추가 상한 미입력'])
        wb['계산 설정'].append(['가공 원자재 길이 상한',plan['manufacturing']['processing_max_length'] or '추가 상한 미입력'])
    if report['has_bk']:
        styled_sheet(wb,'BK 분리 집계',['구분','발주 본수','신규 발주 총길이','조합길이','잔철','총 로스율 %','BOM 수량','확정 수량','미확정 수량','제외 수량'],
            [[r[k]for k in ('label','bar_count','new_stock_length','combined_length','remnant','loss_rate','required_quantity','confirmed_quantity','pending_quantity','excluded_quantity')]
             for r in report['cutting_group_summaries']], [24,18,24,22,22,18,18,18,18,18],paper_size,orientation)
    for sheet in wb:
        sheet.page_setup.orientation=orientation
    output = io.BytesIO(); wb.save(output)
    return output.getvalue()


def export_pdf(plan, paper_size='A4', orientation='portrait', section='all'):
    from .pdf_report import render_pdf
    paper(paper_size)
    report = plan.get('report') or build_report(plan)
    split={'bk_materials':('BK','materials'),'bk_combinations':('BK','combinations'),
           'girder_materials':('GENERAL','materials'),'girder_combinations':('GENERAL','combinations')}
    if section in split:
        partition,section=split[section]
        plan,report=partition_view(plan,partition)
        return render_pdf(plan,report,summary_text(plan,report),notes_text(plan),paper_size,orientation,section,include_audit=False,include_pending=True)
    return render_pdf(plan, report, summary_text(plan, report), notes_text(plan), paper_size, orientation, section)


def export_pdf_zip(plan,paper_size='A4',orientation='portrait'):
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for section,name in [('bk_combinations','BK 조합'),('bk_materials','BK 원자재'),
                             ('girder_combinations','거더 조합'),('girder_materials','거더 원자재')]:
            archive.writestr(name+'.pdf',export_pdf(plan,paper_size,orientation,section))
    return output.getvalue()


def sample_xlsx():
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(['Grade', 'PROFILE', 'Length(mm)', "Q'ty", 'Part Mark'])
    rows = [
        ('SS275', 'H-300×300×10×15', 3500, 6, 'G1'),
        ('SS275', 'H-300×300×10×15', 2400, 8, 'G2'),
        ('SS275', 'H-300×300×10×15', 1800, 6, 'G3'),
        ('SM355', 'H-400×200×8×13', 4200, 4, 'G4'),
        ('SM355', 'H-400×200×8×13', 2700, 6, 'G5'),
        ('SS275', 'C-200×80×7.5×11', 2900, 8, 'G6'),
        ('SS275', 'C-200×80×7.5×11', 1500, 10, 'G7'),
    ]
    for row in rows:
        ws.append(row)
    for col, width in [('A', 20), ('B', 32), ('C', 20), ('D', 15), ('E', 15)]:
        ws.column_dimensions[col].width = width
    ws.freeze_panes = 'A2'
    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()
