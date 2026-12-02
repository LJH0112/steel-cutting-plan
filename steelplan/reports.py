"""Shared, quantity-checked tables for the screen, Excel and PDF."""
from collections import Counter, defaultdict, deque
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fractions import Fraction

from .optimizer import units
from .member_groups import member_group, GENERAL, BK, GROUP_LABELS, group_order

MATERIAL_COLUMNS = [
    ('material', '재질'), ('spec', '규격'), ('length', '길이'), ('quantity', '수량'),
    ('total_weight', '총중량,KG'), ('combined_length', '조합길이'),
    ('combined_weight', '조합중량,KG'), ('remnant', '잔철'), ('utilization', '사용율'), ('remarks', '비고'),
]
COMBINATION_COLUMNS = [
    ('number', '번호'), ('stock_length', '원자재'), ('quantity', '수량'), ('combined_length', '조합길이'),
    ('remnant', '잔철'), ('utilization', '사용율'), ('length', '길이'),
    ('split_count', '등분'), ('total_quantity', '총수량'), ('total_weight', '총중량,KG'), ('remarks', '비고'),
]
# One fixed layout shared by HTML colgroups, Excel and PDF. Widths are relative;
# text never changes them. Heights and font sizes are in print points.
MATERIAL_WIDTHS = [41, 84, 60, 35, 62, 58, 65, 47, 36, 54]
COMBINATION_WIDTHS = [41, 47, 37, 52, 37, 39, 38, 34, 36, 65, 112]
REPORT_ROW_HEIGHT = 24
REPORT_HEADER_HEIGHT = 28
REPORT_FONT_SIZE = 9
REPORT_SCREEN_WIDTH = 1080
REPORT_PAGE_MARGIN = 28


def report_layout(widths):
    return {'widths': widths, 'row_height': REPORT_ROW_HEIGHT,
            'header_height': REPORT_HEADER_HEIGHT, 'font_size': REPORT_FONT_SIZE,
            'screen_width': REPORT_SCREEN_WIDTH}


def rounded(value, digits=3):
    if value is None:
        return None
    number = Decimal(value.numerator) / Decimal(value.denominator) if isinstance(value, Fraction) else Decimal(str(value))
    return float(number.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def known_weight(item, basis):
    if basis == 'unspecified':
        return None
    try:
        value = Decimal(''.join(str(item.get('weight', '')).split()).replace(',', ''))
        if not value.is_finite() or not 0 <= value <= 10**12:
            return None
        weight = Fraction(value)
        return weight / item.get('weight_basis_quantity',item['quantity']) if basis == 'row_total' else weight
    except (ValueError, InvalidOperation, ZeroDivisionError):
        return None


def complete_sum(values):
    values = list(values)
    return None if not values or any(v is None for v in values) else sum(values, Fraction(0))


def exclusion_reason(issue):
    return '발주 길이 초과' if issue['code'] == 'STOCK_LENGTH_EXCEEDED' else issue['reason']


def display_mark(item):
    return '_'.join(v for v in (item.get('assembly_mark',''),item.get('title','')) if v)


def build_report(plan):
    basis = plan['settings'].get('weight_basis', 'unspecified')
    pool = defaultdict(deque)
    source = plan.get('cut_bom', plan['bom'])
    for index, item in enumerate(source):
        if item.get('included', True):
            pool[(member_group(item), item['material'], item['spec'], units(item['length']))].append({
                'index': index, 'row': item.get('source_row') or index + 1,
                'input_index': item.get('input_index') if item.get('input_index') is not None else index,
                'title': item.get('title', ''),
                'display_mark':display_mark(item),'required_inventory_id':item.get('required_inventory_id'),
                'remaining': item['quantity'], 'weight': known_weight(item, basis),
                'role': item.get('role', ''), 'assembly_length': item.get('assembly_length'),
                'assembly_mark': item.get('assembly_mark', ''), 'sheet': item.get('source_sheet', ''),
            })
    groups, weights = {}, defaultdict(list)
    produced = 0
    allocations_by_source = defaultdict(int)
    allocated_quantity, allocated_length = Counter(), Counter()
    group_weights = defaultdict(list)
    for number, pattern in enumerate(plan['patterns'], 1):
        key = pattern.get('cutting_group',GENERAL), pattern['material'], pattern['spec']
        group = groups.setdefault(key, {'cutting_group':key[0], 'material': key[1], 'spec': key[2],
                                       'material_type': pattern['material_type'], 'patterns': []})
        order_length = pattern.get('order_length', pattern['stock_length'])
        p = {'number': number, 'id': pattern['id'], 'stock_length': order_length,
             'usable_stock_length': pattern['stock_length'],
             'quantity': pattern['bar_count'], 'combined_length': pattern['parts_length'],
             'remnant': pattern['remnant'], 'utilization': rounded(100 * Fraction(units(pattern['parts_length']), units(pattern['stock_length'])), 2),
             'kerf_loss': pattern['kerf_loss'], 'cuts': [], 'uncut': pattern.get('uncut', False),
             'direct_order': pattern.get('direct_order', False),
             'stock_source':pattern.get('stock_source','new'),'inventory_id':pattern.get('inventory_id'),
             'approval_id':pattern.get('approval_id'),'cutting_group':key[0]}
        pattern_weights = []
        for cut in pattern['cuts']:
            count = cut['quantity'] * pattern['bar_count']
            remaining, assigned, cut_weights, members = count, [], [], {}
            queue = pool[(*key, units(cut['length']))]
            while remaining:
                if not queue:
                    raise ValueError('출력 수량 검증 실패: BOM보다 많은 절단 부재가 있습니다.')
                inventory_id=pattern.get('inventory_id')
                row=next((r for r in queue if inventory_id and r['required_inventory_id']==inventory_id),None)
                if row is None:row=next((r for r in queue if not r['required_inventory_id']),None)
                if row is None:raise ValueError('연결재가 승인한 실재고에 배정되지 않았습니다.')
                take = min(remaining, row['remaining'])
                assigned.append({'source_index': row['index'], 'row': row['row'], 'title': row['title'],
                                 'input_index': row['input_index'],
                                 'assembly_mark': row['assembly_mark'], 'sheet': row['sheet'],
                                 'display_mark':row['display_mark'],'cutting_group':key[0],
                                 'quantity': take, 'role': row['role'], 'assembly_length': row['assembly_length']})
                mass = None if row['weight'] is None else row['weight'] * take
                pattern_weights.append(mass)
                cut_weights.append(mass)
                member = members.setdefault(row['display_mark'], {'remarks': row['display_mark'],
                    'total_quantity': 0, '_weights': [], 'allocations': []})
                member['total_quantity'] += take
                member['_weights'].append(mass)
                member['allocations'].append(assigned[-1])
                allocations_by_source[row['index']] += take
                allocated_quantity[row['input_index']] += take
                allocated_length[row['input_index']] += units(cut['length']) * take
                remaining -= take
                row['remaining'] -= take
                if row['remaining'] == 0:
                    queue.remove(row)
            for member in members.values():
                member['total_weight'] = rounded(complete_sum(member.pop('_weights')))
            p['cuts'].append({'length': cut['length'], 'split_count': cut['quantity'],
                              'total_quantity': count, 'total_weight': rounded(complete_sum(cut_weights)),
                              'members': list(members.values()), 'allocations': assigned})
            produced += count
        p['rows'] = list(combination_rows(p))
        if not pattern.get('inventory_id'):
            weights[(*key, order_length)].append(complete_sum(pattern_weights))
        group_weights[key].append(complete_sum(pattern_weights))
        group['patterns'].append(p)
    if any(queue for queue in pool.values()):
        raise ValueError('출력 수량 검증 실패: BOM에 계산되지 않은 부재가 있습니다.')
    expected = sum(i['quantity'] for i in source if i.get('included', True))
    if expected != produced:
        raise ValueError('출력 부재 수량이 BOM과 일치하지 않습니다.')
    # Verify the actual member rows used by all three renderers, in addition to
    # the original optimizer's cut counts. Duplicate titles retain source IDs.
    displayed_quantity = Counter()
    for group in groups.values():
        for pattern in group['patterns']:
            for row in pattern['rows']:
                if (sum(a['quantity'] for a in row['allocations']) != row['total_quantity']
                        or any(a['display_mark'] != row['remarks'] for a in row['allocations'])):
                    raise ValueError('부재 번호별 출력 수량 검증 실패')
                for allocation in row['allocations']:
                    displayed_quantity[allocation['input_index']] += allocation['quantity']
    if displayed_quantity != allocated_quantity:
        raise ValueError('부재 번호별 출력 수량이 BOM 배정 수량과 일치하지 않습니다.')

    rows = []
    by_spec = defaultdict(list)
    for order in plan['orders']:
        partition=order.get('cutting_group',GENERAL)
        mass = complete_sum(weights[(partition,order['material'], order['spec'], order['stock_length'])])
        usable_stock = units(order.get('usable_stock_length', order['stock_length'])) * order['quantity']
        row = {'kind': 'detail', 'material': order['material'], 'spec': order['spec'],
               'cutting_group':partition,
               'length': order['stock_length'], 'quantity': order['quantity'], 'total_weight': None,
               'combined_length': order['parts_length'], 'combined_weight': rounded(mass),
               'remnant': order['remnant'], 'utilization': rounded(100 * Fraction(units(order['parts_length']), usable_stock), 2),
               'stock_total': order['total_length'], '_usable_stock': usable_stock, '_mass': mass,
               'remarks': '직접 발주' if order.get('direct_order') else ''}
        by_spec[(partition,row['material'], row['spec'])].append(row)

    def total(details, material, spec, kind):
        stock = sum(units(d['stock_total']) for d in details)
        usable_stock = sum(d['_usable_stock'] for d in details)
        parts = sum(units(d['combined_length']) for d in details)
        return {'kind': kind, 'material': material, 'spec': spec, 'length': stock / 1000,
                'quantity': sum(d['quantity'] for d in details), 'total_weight': None,
                'combined_length': parts / 1000, 'combined_weight': rounded(complete_sum(d['_mass'] for d in details)),
                'remnant': rounded(sum(Decimal(str(d['remnant'])) for d in details)),
                'utilization': rounded(100 * Fraction(parts, usable_stock), 2) if usable_stock else 0, 'remarks': ''}

    has_bk=any(member_group(i)==BK for i in plan['bom'])
    if has_bk:
        # Keep the BK section visible even when every BK part needs approval.
        for item in plan['bom']:
            if member_group(item)==BK:
                key=(BK,item['material'],item['spec'])
                groups.setdefault(key,{'cutting_group':BK,'material':key[1],'spec':key[2],
                    'material_type':item.get('material_type',''),'patterns':[]})
    details = []
    material_partitions={}
    for partition in (GENERAL,BK):
        sections=[(key,values) for key,values in sorted(by_spec.items()) if key[0]==partition]
        section_rows=[]
        section_details=[]
        for (_,material,spec),group_rows in sections:
            section_rows.extend(sorted(group_rows,key=lambda r:r['length']))
            subtotal=total(group_rows,material,spec+' 소계','subtotal')
            section_rows.append({**subtotal,'cutting_group':partition})
            section_details.extend(group_rows)
        material_partitions[partition]=section_rows+[{**total(section_details,'전체 합계','','grand_total'),'cutting_group':partition}]
        if not sections and not (has_bk and any(member_group(i)==partition for i in plan['bom'])):continue
        if has_bk:
            row={key:None for key,_ in MATERIAL_COLUMNS}
            rows.append({**row,'kind':'section_header','material':GROUP_LABELS[partition],
                         'cutting_group':partition})
        rows.extend(section_rows)
        details.extend(section_details)
        if has_bk:
            section_total=total(section_details,'','BK 합계' if partition==BK else '일반 합계','group_total')
            rows.append({**section_total,'cutting_group':partition})
    rows.append(total(details, '전체 합계', '', 'grand_total'))
    for row in [*rows,*[r for rs in material_partitions.values() for r in rs]]:
        row.pop('_mass', None)
        row.pop('_usable_stock', None)
    for key, group in groups.items():
        bars = sum(p['quantity'] for p in group['patterns'])
        stock = sum(units(p['stock_length']) * p['quantity'] for p in group['patterns'])
        usable_stock = sum(units(p['usable_stock_length']) * p['quantity'] for p in group['patterns'])
        combined = sum(units(p['combined_length']) * p['quantity'] for p in group['patterns'])
        group['unit_weight'] = None  # Never infer unit mass from a sample PDF or BOM.
        group['total'] = {'number': '합 계', 'stock_length': stock / 1000, 'quantity': bars,
                          'combined_length': combined / 1000,
                          'remnant': sum(units(p['remnant']) * p['quantity'] for p in group['patterns']) / 1000,
                          'utilization': rounded(100 * Fraction(combined, usable_stock), 2) if usable_stock else 0, 'length': None,
                          'split_count': None, 'total_quantity': sum(c['total_quantity'] for p in group['patterns'] for c in p['cuts']),
                          'total_weight': rounded(complete_sum(group_weights[key])), 'remarks': ''}
        group['pending_quantity']=sum(i.get('pending_quantity',0) for i in plan['bom']
            if (member_group(i),i['material'],i['spec'])==key) if has_bk and key[0]==BK else 0

    def display_row(row):
        display = dict(row)
        if row['kind'] == 'detail':
            for key in ('total_weight', 'combined_length', 'combined_weight', 'remnant', 'utilization'):
                display[key] = None
        elif row['kind'] == 'subtotal':
            display['material'], display['spec'] = '', '소 계'
        elif row['kind'] in ('section_header','group_total'):
            pass
        else:
            display['material'], display['spec'] = '', '합 계'
        return display
    display_rows = [display_row(row) for row in rows]
    assemblies = {a['input_index']: a for a in plan.get('splices', [])}
    reconciliation = []
    for index, item in enumerate(plan['bom']):
        included, qty = item.get('included', True), item['quantity']
        assembly = assemblies.get(index)
        expected_pieces = qty * (assembly['whole_bars_per_part'] + assembly['tail_connector_count']) if assembly else qty
        expected_length = units(item['length']) * qty
        if assembly:
            expected_length += units(assembly['allowance_per_joint']) * assembly['joint_count'] * qty
        expected=plan.get('expected_components',{}).get(index)
        target=(expected['quantity'],expected['length']) if expected is not None else ((expected_pieces,expected_length) if included else (0,0))
        if (allocated_quantity[index], allocated_length[index]) != target:
            raise ValueError(f"원본 {item.get('source_row') or index + 1}행의 제작 수량 또는 길이가 일치하지 않습니다.")
        confirmed=item.get('confirmed_quantity',qty if included else 0)
        pending=item.get('pending_quantity',0)
        reconciliation.append({'row': item.get('source_row') or index + 1, 'title': item.get('title', ''),
            'cutting_group':member_group(item),
            'assembly_mark': item.get('assembly_mark', ''), 'sheet': item.get('source_sheet', ''),
            'material': item['material'], 'spec': item['spec'], 'required_quantity': qty,
            'planned_quantity': confirmed, 'excluded_quantity':qty-confirmed-pending,'pending_quantity':pending,
            'component_quantity': allocated_quantity[index], 'status':'미확정 수량 있음' if pending else '이음 승인 대상' if assembly else '계산 포함' if included else '사용자 동의 제외'})
    excluded = [{**e, 'display_reason': exclusion_reason(e)} for e in plan.get('excluded', [])]
    part_marks = {}
    for row in reconciliation:
        if row['sheet'] != 'TS BOM LIST':
            continue
        key = row['cutting_group'],row['material'], row['spec'], row['title']
        member = part_marks.setdefault(key, {'cutting_group':key[0],'material': key[1], 'spec': key[2], 'title': key[3],
            'required_quantity': 0, 'planned_quantity': 0, 'excluded_quantity': 0, 'component_quantity': 0,'pending_quantity':0})
        for field in ('required_quantity','planned_quantity','excluded_quantity','component_quantity','pending_quantity'):
            member[field] += row[field]
    for member in part_marks.values():
        if member['required_quantity'] != member['planned_quantity'] + member['excluded_quantity']+member['pending_quantity']:
            raise ValueError(f"Part Mark {member['title']}의 수량 검증 실패")
        member['status'] = '미확정 포함 수량 일치' if member['pending_quantity'] else '일치' if not member['excluded_quantity'] else '예외 포함 일치 · 제외 내역 확인'
    group_summaries=[]
    for partition in (GENERAL,BK):
        sources=[r for r in reconciliation if r['cutting_group']==partition]
        if not sources:continue
        patterns=[p for p in plan['patterns'] if p.get('cutting_group',GENERAL)==partition]
        orders=[o for o in plan['orders'] if o.get('cutting_group',GENERAL)==partition]
        stock=sum(units(p['stock_length'])*p['bar_count'] for p in patterns)
        combined=sum(units(p['parts_length'])*p['bar_count'] for p in patterns)
        cut=sum(units(p['parts_length'])*p['bar_count'] for p in patterns if not (p.get('uncut') or p.get('direct_order')))
        remnant=sum(units(p['remnant'])*p['bar_count'] for p in patterns)
        finished=sum(units(i['length'])*r['planned_quantity'] for i,r in zip(plan['bom'],reconciliation) if r['cutting_group']==partition)
        group_summaries.append({'cutting_group':partition,'label':GROUP_LABELS[partition],
            'required_quantity':sum(r['required_quantity'] for r in sources),
            'confirmed_quantity':sum(r['planned_quantity'] for r in sources),
            'pending_quantity':sum(r['pending_quantity'] for r in sources),
            'excluded_quantity':sum(r['excluded_quantity'] for r in sources),
            'bar_count':sum(o['quantity'] for o in orders),
            'new_stock_length':sum(o['total_length'] for o in orders),
            'stock_length':stock/1000,
            'combined_length':combined/1000,'cut_length':cut/1000,'remnant':remnant/1000,
            'loss_rate':rounded(100*Fraction(stock-finished,stock),2) if stock else 0})
    if sum(r['required_quantity'] for r in group_summaries)!=sum(i['quantity'] for i in plan['bom']):
        raise ValueError('BK 분리 전후 원본 BOM 수량 검증 실패')
    ordered_groups=sorted(groups.values(),key=lambda g:(group_order(g['cutting_group']),g['material'],g['spec'])) if has_bk else list(groups.values())
    partition_reports={partition:{'material_rows':rs,'material_display_rows':[display_row(r) for r in rs],
        'combination_groups':[g for g in ordered_groups if g['cutting_group']==partition]}
        for partition,rs in material_partitions.items()}
    return {'material_columns': [{'key': k, 'label': label} for k, label in MATERIAL_COLUMNS],
            'combination_columns': [{'key': k, 'label': label} for k, label in COMBINATION_COLUMNS],
            'material_layout': report_layout(MATERIAL_WIDTHS),
            'combination_layout': report_layout(COMBINATION_WIDTHS),
            'material_rows': rows, 'material_display_rows': display_rows,
            'combination_groups':ordered_groups, 'excluded': excluded, 'reconciliation': reconciliation,
            'has_bk':has_bk,'cutting_group_summaries':group_summaries,
            'partition_reports':partition_reports,
            'weight_basis': basis, 'output_piece_count': produced, 'quantity_verified': True,
            'member_quantity_verified': True,
            'import_exclusions': plan.get('import_audit', {}).get('exclusions', []),
            'part_mark_reconciliation': list(part_marks.values()),
            'allocations_by_source': dict(allocations_by_source)}


def combination_rows(pattern):
    """One member number per row; the length and per-bar count share a group.

    A member's allocated total need not be divisible by the pattern's bar count.
    Keep the original split_count once for the whole length group, rather than
    rounding a per-member split count or altering the physical cutting pattern.
    """
    if 'rows' in pattern:
        yield from pattern['rows']
        return
    common = {key: pattern[key] for key, _ in COMBINATION_COLUMNS[:6]}
    for cut in pattern['cuts']:
        for index, member in enumerate(cut['members']):
            yield {**common, **member, 'length': cut['length'], 'split_count': cut['split_count'],
                   'length_start': index == 0, 'length_rowspan': len(cut['members']) if index == 0 else 0}
