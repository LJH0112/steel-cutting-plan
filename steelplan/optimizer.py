"""Integer cutting-stock model with separate purchase and usable lengths."""
import time
from math import gcd
from functools import reduce
from collections import Counter, defaultdict
from decimal import Decimal

from ortools.sat.python import cp_model

from .models import OptimizeRequest
from .materials import DIRECT_ORDER_TYPES, classify_material
from .member_groups import member_group, group_order

SCALE = 1000  # Integer model precision is 0.001 mm.
MIN_REMAINDER = 30 * SCALE + 1


def units(value):
    return int(Decimal(str(value)) * SCALE)


def mm(value):
    return round(value / SCALE, 3)


def greedy(lengths, demands, stocks, kerf, minimum_remnant=MIN_REMAINDER, inventory=(), reservations=None,
           smallest=False, *, fresh_minimum_remnant=None, uncut_sizes=()):
    if fresh_minimum_remnant is None:
        fresh_minimum_remnant = minimum_remnant
    bars, remaining = [], list(demands)
    available = {r['id']: r['quantity'] for r in inventory}
    by_id = {r['id']: r for r in inventory}

    def insert(i, required_id=None):
        size = lengths[i] + kerf
        candidates = [(b['capacity'] - b['used'] - size, j) for j,b in enumerate(bars)
                      if b['capacity']-b['used'] >= size and (required_id is None or b.get('inventory_id') == required_id)]
        if candidates:
            bar = bars[min(candidates)[1]]
        else:
            inv = [r for r in inventory if available[r['id']] and r['length'] >= size+minimum_remnant
                   and (required_id is None or r['id'] == required_id)]
            if inv:
                row = min(inv, key=lambda r: (r['length'], r['id']))
                available[row['id']] -= 1
                bar = {'capacity': row['length']-minimum_remnant, 'used':0, 'counts':[0]*len(lengths),
                       'inventory_id': row['id'], 'stock': row['length']}
            else:
                if required_id:
                    raise ValueError('승인한 연결재의 확인 재고가 부족하거나 승인 후보가 서로 충돌합니다.')
                fits = [s for s in stocks if s >= size + fresh_minimum_remnant]
                if lengths[i] in uncut_sizes and (smallest or not fits):
                    bar = {'capacity': lengths[i], 'used': 0, 'counts': [0] * len(lengths),
                           'stock': lengths[i], 'uncut': True}
                elif not fits:
                    raise ValueError('절단 부재가 허용 발주 길이에 들어가지 않습니다.')
                else:
                    capacity = fits[0] if smallest else fits[-1]
                    bar = {'capacity': capacity - fresh_minimum_remnant, 'used': 0, 'counts': [0] * len(lengths)}
            bars.append(bar)
        bar['used'] += lengths[i] if bar.get('uncut') else size
        bar['counts'][i] += 1

    for (inventory_id, i), qty in sorted((reservations or {}).items()):
        if inventory_id not in by_id:
            raise ValueError('확인되지 않은 잔재를 연결재에 사용할 수 없습니다.')
        for _ in range(qty):
            insert(i, inventory_id)
            remaining[i] -= 1
    for i in sorted(range(len(lengths)), key=lambda j: -lengths[j]):
        for _ in range(remaining[i]): insert(i)
    for bar in bars:
        if 'stock' not in bar:
            bar['stock'] = next(s for s in stocks if s - bar['used'] >= fresh_minimum_remnant)
    return sorted(bars, key=lambda b: (-b['stock'], -b['used']))


def solve_group(lengths, demands, stocks, kerf, seconds, objective='total_length', inventory=(), reservations=None,
                minimum_remnant=MIN_REMAINDER, *, fresh_minimum_remnant=None, stock_extra=0, allow_uncut=False):
    if fresh_minimum_remnant is None:
        fresh_minimum_remnant = minimum_remnant
    uncut_sizes = set(stocks).intersection(lengths) if allow_uncut else set()

    def score(bars):
        fresh = [b for b in bars if not b.get('inventory_id')]
        pair = sum(b['stock'] - stock_extra for b in fresh), len(fresh)
        return pair if objective == 'total_length' else pair[::-1]

    alternatives = [greedy(lengths, demands, stocks, kerf, minimum_remnant, inventory, reservations, small,
                           fresh_minimum_remnant=fresh_minimum_remnant, uncut_sizes=uncut_sizes)
                    for small in (False, True)]
    if inventory and stocks and not reservations and all(
            length in uncut_sizes or length + kerf + fresh_minimum_remnant <= max(stocks) for length in lengths):
        alternatives += [greedy(lengths, demands, stocks, kerf, minimum_remnant, smallest=small,
                                fresh_minimum_remnant=fresh_minimum_remnant, uncut_sizes=uncut_sizes)
                         for small in (False, True)]
    initial = min(alternatives, key=score)
    n = len(lengths)
    # A length-optimal solution may use MORE bars than any greedy incumbent.
    # One part per bar is the safe upper bound; the model-size fallback below
    # must report FEASIBLE rather than falsely prove a truncated optimum.
    count = sum(demands) if objective=='total_length' else min(sum(demands),len(initial)+sum(r['quantity'] for r in inventory))
    stock_choices = [(s,None) for s in stocks]+[(r['length'],r['id']) for r in inventory]
    # Bound model memory for large BOMs; the valid initial plan remains available.
    if count * (n + len(stock_choices)) > 30000 or seconds <= 0:
        return initial, 'FEASIBLE', '모델 크기 또는 전체 시간 제한: 검증된 휴리스틱 조합', None

    model = cp_model.CpModel()
    choices, cuts, loads, active = [], [], [], []
    capacities = [stock - (minimum_remnant if inventory_id else fresh_minimum_remnant)
                  for stock, inventory_id in stock_choices]
    largest_capacity = max(capacities)
    for b in range(count):
        y = [model.new_bool_var(f's_{b}_{s}') for s in range(len(stock_choices))]
        on = model.new_bool_var(f'on_{b}')
        model.add(sum(y) == on)
        x = [model.new_int_var(0, min(demands[i], max(int(lengths[i] in uncut_sizes),
                                                    largest_capacity // (lengths[i] + kerf))),
                               f'x_{b}_{i}') for i in range(n)]
        hint = initial[b] if b < len(initial) else None
        load = sum((lengths[i] + kerf) * x[i] for i in range(n))
        if uncut_sizes and kerf:
            # A fresh bar can skip kerf only when it is one piece's exact length.
            uncut = model.new_bool_var(f'uncut_{b}')
            model.add(sum(y[:len(stocks)]) == 1).only_enforce_if(uncut)
            model.add(sum(x) == 1).only_enforce_if(uncut)
            model.add(sum(lengths[i] * x[i] for i in range(n)) ==
                      sum(stock * chosen for stock, chosen in zip(stocks, y))).only_enforce_if(uncut)
            model.add_hint(uncut, int(bool(hint and hint.get('uncut'))))
            load -= kerf * uncut
        capacity = sum(cap * chosen for cap, chosen in zip(capacities, y))
        model.add(load <= capacity)
        model.add(sum(x) >= on)
        choices.append(y)
        cuts.append(x)
        loads.append(load)
        active.append(on)
        model.add_hint(on, int(hint is not None))
        for j,(s,inventory_id) in enumerate(stock_choices):
            model.add_hint(y[j], int(hint is not None and (s,inventory_id)==(hint['stock'],hint.get('inventory_id'))))
        for i in range(n):
            model.add_hint(x[i], hint['counts'][i] if hint else 0)
        if b:
            model.add(sum(s*choices[b-1][j] for j,(s,_) in enumerate(stock_choices)) >=
                      sum(s*y[j] for j,(s,_) in enumerate(stock_choices)))
    for i in range(n):
        model.add(sum(cuts[b][i] for b in range(count)) == demands[i])
    for j,row in enumerate(inventory,len(stocks)):
        model.add(sum(choices[b][j] for b in range(count)) <= row['quantity'])
        for (inventory_id,i),qty in (reservations or {}).items():
            if inventory_id == row['id']:
                reserved = []
                for b in range(count):
                    value = model.new_int_var(0,demands[i],f'reserved_{j}_{i}_{b}')
                    model.add(value==cuts[b][i]).only_enforce_if(choices[b][j])
                    model.add(value==0).only_enforce_if(choices[b][j].Not())
                    reserved.append(value)
                model.add(sum(reserved)>=qty)
    # Exact lexicographic priorities, bounded in integer units to avoid floats.
    nominal_stocks = [stock - stock_extra for stock in stocks]
    divisor = reduce(gcd, nominal_stocks, 0) or 1
    total_length = sum((s//divisor)*choices[b][j] for b in range(count) for j,s in enumerate(nominal_stocks))
    fresh_count = sum(choices[b][j] for b in range(count) for j in range(len(stocks)))
    model.minimize(total_length*(count+1)+fresh_count if objective=='total_length'
                   else fresh_count*(count*max(nominal_stocks, default=0)//divisor+1)+total_length)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.05, seconds)
    solver.parameters.num_search_workers = 2
    solver.parameters.random_seed = 42
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        if status in (cp_model.INFEASIBLE, cp_model.MODEL_INVALID):
            raise RuntimeError('절단 모델 검증에 실패했습니다. 입력값과 계산 로그를 확인해 주세요.')
        return initial, 'FEASIBLE', '시간 제한: 검증된 초기 조합을 반환했습니다.', None
    result = []
    for b in range(count):
        if solver.value(active[b]):
            stock,inventory_id = next(choice for j,choice in enumerate(stock_choices) if solver.value(choices[b][j]))
            result.append({'stock':stock,'counts':[solver.value(cuts[b][i]) for i in range(n)],
                           **({'inventory_id':inventory_id} if inventory_id else {})})
    proven = status == cp_model.OPTIMAL
    return result, 'OPTIMAL' if proven else 'FEASIBLE', '최적해 증명 완료' if proven else '시간 내 최선의 조합 (최적해 미확정)', round(solver.best_objective_bound, 3)


def optimize(request: OptimizeRequest, stock_lengths_by_type=None, inventory=(), minimum_remnant=MIN_REMAINDER,
             *, h_beam_extra_length=None):
    started = time.monotonic()
    if sum(item.quantity for item in request.items) > 5000:
        raise ValueError('총 부재 수량은 5,000개 이하여야 합니다.')
    grouped = defaultdict(Counter)
    for item in request.items:
        grouped[(member_group(item), item.material, item.spec)][units(item.length)] += item.quantity
    if len(grouped) > 100:
        raise ValueError('재질·규격 그룹은 최대 100개까지 지원합니다.')
    typed_stock = stock_lengths_by_type is not None
    h_beam_policy = typed_stock and h_beam_extra_length is not None
    if not typed_stock and request.stock_lengths is None:
        raise ValueError('발주 길이 설정이 필요합니다.')
    kerf = units(request.kerf)
    orders, patterns, statuses = [], [], []
    total_stock = total_new_stock = total_parts = total_cut = total_kerf = total_remnant = 0
    inventory_total = inventory_count = 0
    for index, ((partition, material, spec), demand) in enumerate(sorted(grouped.items(),key=lambda entry:(group_order(entry[0][0]),*entry[0][1:]))):
        kind = classify_material(spec)
        direct_order = typed_stock and kind in DIRECT_ORDER_TYPES
        h_beam = h_beam_policy and kind == 'H빔'
        stock_extra = units(h_beam_extra_length) if h_beam else 0
        fresh_floor = 0 if h_beam or direct_order else minimum_remnant
        lengths = sorted(demand, reverse=True)
        allowed_inventory = {}
        if direct_order:
            nominal_stocks = []
            stocks = lengths
            combinations = ((length, '', [(length, 1)], demand[length]) for length in lengths)
            status, detail = 'OPTIMAL', '부재 길이와 수량 그대로 정길이 발주'
        else:
            configured = stock_lengths_by_type.get(kind, ()) if typed_stock else request.stock_lengths
            nominal_stocks = [units(s) for s in configured]
            stocks = [s + stock_extra for s in nominal_stocks]
            demands = [demand[length] for length in lengths]
            group_inventory = [{'id': r.id, 'length': units(r.length), 'quantity': r.quantity} for r in inventory
                               if r.confirmed and (r.cutting_group, r.material, r.spec) == (partition, material, spec)]
            allowed_inventory = {r['id']: r['length'] for r in group_inventory}
            capacity = max([s - fresh_floor for s in stocks] +
                           [s - minimum_remnant for s in allowed_inventory.values()], default=0)
            for length in lengths:
                if length + kerf > capacity and not (h_beam and length in stocks):
                    requirement = ('절단 손실을 포함해 사용 가능 길이 이하여야 합니다.' if h_beam else
                                   '절단 손실과 30mm 초과 잔재를 고려해 더 긴 발주 길이를 지정해 주세요.')
                    raise ValueError(f'{material} / {spec}: {mm(length):g}mm 부재는 발주 길이에 들어가지 않습니다. '
                                     f'{requirement}')
            reservations = Counter()
            for item in request.items:
                if (member_group(item), item.material, item.spec) == (partition, material, spec) and item.required_inventory_id:
                    reservations[item.required_inventory_id, lengths.index(units(item.length))] += item.quantity
            remaining = max(0, request.time_limit - (time.monotonic() - started))
            allowance = remaining / (len(grouped) - index)
            bars, status, detail, _ = solve_group(lengths, demands, stocks, kerf, allowance, request.objective,
                                                  group_inventory, reservations, minimum_remnant,
                                                  fresh_minimum_remnant=fresh_floor, stock_extra=stock_extra,
                                                  allow_uncut=h_beam)
            # Independent checks also cover fallback patterns.
            actual = [sum(bar['counts'][i] for bar in bars) for i in range(len(lengths))]
            if actual != demands:
                raise RuntimeError('부재 수량 검증 실패')
            for (inventory_id, i), qty in reservations.items():
                if sum(b['counts'][i] for b in bars if b.get('inventory_id') == inventory_id) < qty:
                    raise RuntimeError('연결재 재고 배정 검증 실패')
            used_ids = Counter(b['inventory_id'] for b in bars if b.get('inventory_id'))
            if any(used_ids[r['id']] > r['quantity'] for r in group_inventory):
                raise RuntimeError('재고 수량 초과')
            identical = Counter((b['stock'], b.get('inventory_id', ''), tuple(b['counts'])) for b in bars)
            combinations = ((stock, inventory_id, [(l, q) for l, q in zip(lengths, counts) if q], repeats)
                            for (stock, inventory_id, counts), repeats in sorted(identical.items(), reverse=True))
        kind = kind or '미지원 자재'
        statuses.append({'material': material, 'spec': spec, 'material_type': kind, 'cutting_group':partition,
                         'allowed_lengths': [mm(s) for s in nominal_stocks], 'status': status, 'detail': detail})
        by_stock = defaultdict(lambda: {'quantity': 0, 'parts_length': 0, 'kerf_loss': 0, 'remnant': 0})
        for stock, inventory_id, cuts, repeats in combinations:
            piece_count = sum(q for _, q in cuts)
            parts = sum(l * q for l, q in cuts)
            uncut = h_beam and not inventory_id and piece_count == 1 and parts == stock
            loss = 0 if uncut or direct_order else kerf * piece_count
            remnant = stock - parts - loss
            if inventory_id:
                valid = remnant >= minimum_remnant and allowed_inventory.get(inventory_id) == stock
            else:
                valid = remnant >= fresh_floor and stock in stocks
            if not valid:
                raise RuntimeError('잔재 또는 발주 길이 검증 실패')
            pattern = {'id': f'CP-{len(patterns) + 1:03d}', 'material': material, 'spec': spec, 'material_type': kind,
                       'cutting_group': partition, 'stock_length': mm(stock), 'bar_count': repeats,
                       'stock_source': 'inventory' if inventory_id else 'new', 'inventory_id': inventory_id or None,
                       'cuts': [{'length': mm(l), 'quantity': q} for l, q in cuts],
                       'piece_count': piece_count, 'parts_length': mm(parts), 'kerf_loss': mm(loss),
                       'remnant': mm(remnant), 'loss_rate': round(100 * (stock - parts) / stock, 2)}
            if h_beam and not inventory_id:
                pattern['order_length'] = mm(stock - stock_extra)
            if uncut:
                pattern['uncut'] = True
            if direct_order:
                pattern['direct_order'] = True
            patterns.append(pattern)
            if inventory_id:
                inventory_total += stock*repeats
                inventory_count += repeats
            else:
                total_new_stock += (stock - stock_extra) * repeats
                row = by_stock[stock]
                for key, value in [('quantity', 1), ('parts_length', parts), ('kerf_loss', loss), ('remnant', remnant)]:
                    row[key] += value * repeats
            total_stock += stock * repeats
            total_parts += parts * repeats
            if not (uncut or direct_order):
                total_cut += parts * repeats
            total_kerf += loss * repeats
            total_remnant += remnant * repeats
        for stock, row in sorted(by_stock.items()):
            order_length = stock - stock_extra
            order = {'material': material, 'spec': spec, 'material_type': kind, 'stock_length': mm(order_length),
                     'cutting_group': partition, 'quantity': row['quantity'],
                     'total_length': mm(order_length * row['quantity']), 'parts_length': mm(row['parts_length']),
                     'kerf_loss': mm(row['kerf_loss']), 'remnant': mm(row['remnant']),
                     'loss_rate': round(100 * (row['kerf_loss'] + row['remnant']) / (stock * row['quantity']), 2)}
            if h_beam:
                order['usable_stock_length'] = mm(stock)
            if direct_order:
                order['direct_order'] = True
            orders.append(order)
    return {'summary': {'bar_count': sum(o['quantity'] for o in orders),
                        'piece_count': sum(i.quantity for i in request.items), 'group_count': len(grouped),
                        'total_stock_length': mm(total_stock), 'total_parts_length': mm(total_parts),
                        'total_cut_length': mm(total_cut),
                        'total_kerf_loss': mm(total_kerf), 'total_remnant': mm(total_remnant),
                        'loss_rate': round(100*(total_stock-total_parts)/total_stock,2) if total_stock else 0,
                        'total_new_stock_length':mm(total_new_stock),
                        'inventory_input_length':mm(inventory_total), 'inventory_bar_count':inventory_count,
                        'optimal': all(s['status'] == 'OPTIMAL' for s in statuses),
                        'elapsed_seconds': round(time.monotonic() - started, 2)},
            'settings': {'stock_lengths': sorted({float(s) for s in request.stock_lengths}) if stock_lengths_by_type is None
                         else sorted({float(s) for values in stock_lengths_by_type.values() for s in values}),
                         'stock_lengths_by_type': {k: [float(s) for s in v] for k, v in stock_lengths_by_type.items()}
                         if typed_stock else {}, 'kerf': float(request.kerf),
                         **({'h_beam_extra_length': float(h_beam_extra_length)} if h_beam_policy else {}),
                         'minimum_remnant_exclusive': 30, 'time_limit': request.time_limit,
                         'objective': '신규 발주 총길이 최소 → 신규 발주 본수 최소' if request.objective=='total_length' else '발주 본수 최소 → 총 발주 길이 최소'},
            'orders': orders, 'patterns': patterns, 'statuses': statuses,
            'bom': [i.model_dump(mode='json') for i in request.items]}
