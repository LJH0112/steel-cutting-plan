'use strict';
const $ = id => document.getElementById(id);
const state = {file: null, sheets: [], items: [], issues: [], result: null, working: false, validationVersion: 0, importAudit: null};
state.approvedCandidates = new Set();
state.proposalToken = null;
const fields = {material: '재질', spec: '규격', length: '길이 (mm)', quantity: '수량'};
const fmt = value => Number(value).toLocaleString('ko-KR', {maximumFractionDigits: 3});
const esc = value => String(value).replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));

function error(message) {
  $('alert').textContent = message;
  $('alert').hidden = false;
  $('alert').scrollIntoView({behavior: 'smooth', block: 'center'});
}
function clearError() { $('alert').hidden = true; }
function busy(on, title = '처리 중입니다', description = '잠시만 기다려 주세요.') {
  state.working = on;
  $('busy').hidden = !on;
  $('busy-title').textContent = title;
  $('busy-description').textContent = description;
  document.body.setAttribute('aria-busy', String(on));
}
async function responseError(response) {
  try { const data = await response.json(); return typeof data.detail === 'string' ? data.detail : '입력값을 확인해 주세요.'; }
  catch { return `요청에 실패했습니다 (${response.status}). 서버 상태를 확인해 주세요.`; }
}
async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let data;
    try { data = await response.json(); } catch { data = {detail: `요청 실패 (${response.status})`}; }
    const failure = new Error(typeof data.detail === 'string' ? data.detail : '입력값을 확인해 주세요.');
    failure.data = data;
    throw failure;
  }
  return response.json();
}
function clearResults() {
  $('input-details').open = true;
  state.result = null;
  $('exports').hidden = true;
  $('result-content').hidden = true;
  $('result-empty').hidden = false;
  $('result-badge').textContent = 'READY WHEN YOU ARE';
  $('step3').classList.remove('current');
}
function clearBOM() {
  state.validationVersion++;
  state.items = [];
  state.approvedCandidates.clear();state.proposalToken=null;
  $('review-panel').hidden=true;
  state.importAudit = null;
  $('import-preview').hidden = true;
  state.validationPending = false;
  state.eligibleRows = 0;
  state.exclusionToken = null;
  state.issues = [];
  $('splice-preview').hidden = true;
  $('issues-section').hidden = true;
  $('exclude-invalid').checked = false;
  $('bom-section').hidden = true;
  $('optimize').disabled = true;
  $('calculate-hint').textContent = 'BOM 데이터를 먼저 불러와 주세요.';
  $('step2').classList.remove('current');
  clearResults();
}
function fileForm() {
  const form = new FormData();
  form.append('file', state.file);
  return form;
}
function sheetForm() {
  const form = fileForm();
  form.append('sheet', $('sheet').value);
  form.append('header_row', $('header-row').value);
  form.append('kerf', $('kerf').value);
  form.append('splice_allowance', $('splice-allowance').value);
  form.append('reusable_remnant_min', $('reuse-min').value);
  form.append('enable_splice_planning', String($('enable-splice').checked));
  form.append('manufacturing_settings',JSON.stringify(manufacturingControls()));
  return form;
}
function renderMapping(headers, mapping, locked = false) {
  $('mapping').replaceChildren();
  for (const [field, label] of Object.entries(fields)) {
    const wrapper = document.createElement('label');
    wrapper.textContent = label;
    const select = document.createElement('select');
    select.id = `map-${field}`;
    select.disabled = locked;
    const empty = new Option('열을 선택하세요', '');
    select.add(empty);
    headers.forEach((header, index) => {
      if (header) select.add(new Option(`${index + 1}열 · ${header}`, String(index)));
    });
    select.value = mapping[field] === undefined ? '' : String(mapping[field]);
    select.addEventListener('change', clearBOM);
    wrapper.append(select);
    $('mapping').append(wrapper);
  }
}
async function loadPreview() {
  clearBOM();
  const mapping = {};
  for (const field of Object.keys(fields)) {
    const value = $(`map-${field}`).value;
    if (value === '') throw new Error(`${fields[field]} 열을 선택해 주세요.`);
    mapping[field] = Number(value);
  }
  const form = sheetForm();
  form.append('mapping', JSON.stringify(mapping));
  const data = await api('/api/preview', {method: 'POST', body: form});
  if (data.errors.length) throw new Error('BOM의 다음 오류를 수정한 후 다시 업로드해 주세요. 일부 행만 계산하지 않습니다.\n' +
    data.errors.map(item => `${item.row}행 / ${item.title || '번호 없음'} / ${item.spec} / ${item.length}mm: ${item.message}`).join('\n'));
  state.items = data.items;
  state.importAudit = data.import_audit || null;
  renderImportExclusions('import-preview', 'import-preview-body', 'import-preview-summary', state.importAudit);
  const count = data.items.reduce((sum, item) => sum + item.quantity, 0);
  const bkCount=data.items.filter(i=>i.cutting_group==='BK').reduce((sum,i)=>sum+i.quantity,0);
  $('bom-count').textContent = `${fmt(data.items.length)}행 · ${fmt(count)}개`+(bkCount ? ` · BK ${fmt(bkCount)}개 / 일반 ${fmt(count-bkCount)}개` : '');
  $('bom-body').innerHTML = data.items.slice(0, 100).map((item, index) => `<tr><td>${item.source_row || index + 1}</td><td>${esc(item.title)}</td><td>${esc(item.material)}</td><td>${esc(item.spec)}</td><td class="numeric">${fmt(item.length)}</td><td class="numeric">${fmt(item.quantity)}</td></tr>`).join('');
  $('bom-more').textContent = `${data.items.length > 100 ? '화면에는 첫 100행을 표시합니다. ' : ''}빈 행 및 합계 행을 제외했습니다. ${data.skipped_rows?.map(r => `${r.row}행: ${r.reason}`).join(' / ') || ''} 길이 단위: mm`;
  $('bom-section').hidden = false;
  applyValidation(data);
  $('step2').classList.add('current');
}
async function loadFile(file) {
  if (state.working || !file) return;
  clearError(); clearBOM();
  state.file = null;
  $('mapping-panel').hidden = true;
  $('file-title').textContent = '엑셀 BOM 파일을 올려주세요';
  $('file-description').textContent = '파일을 여기로 끌어오거나 아래 버튼으로 선택하세요';
  if (!/\.xlsx?$/i.test(file.name)) return error('.xls 또는 .xlsx 파일을 선택해 주세요.');
  if (file.size > 10 * 1024 * 1024) return error('엑셀 파일은 10MB 이하만 업로드할 수 있습니다.');
  state.file = file;
  busy(true, 'BOM을 읽고 있습니다', '시트와 재질·규격·길이·수량 열을 확인하고 있습니다.');
  try {
    const data = await api('/api/inspect', {method: 'POST', body: fileForm()});
    state.sheets = data.sheets;
    $('sheet').replaceChildren(...data.sheets.map(s => new Option(s.name, s.name)));
    $('sheet').value = data.suggested_sheet;
    const sheet = data.sheets.find(s => s.name === data.suggested_sheet);
    $('header-row').value = sheet.header_row;
    renderMapping(sheet.headers, sheet.mapping, sheet.locked);
    $('sheet').disabled = Boolean(sheet.locked);
    $('header-row').readOnly = Boolean(sheet.locked);
    $('headers').disabled = Boolean(sheet.locked);
    $('mapping-panel').hidden = false;
    $('file-title').textContent = file.name;
    $('file-description').textContent = `${fmt(file.size / 1024)} KB · 시트와 열을 확인해 주세요`;
    if (Object.keys(sheet.mapping).length === 4) await loadPreview();
  } catch (e) { error(e.message); }
  finally { busy(false); }
}
$('file').addEventListener('change', event => { loadFile(event.target.files[0]); event.target.value = ''; });
['dragenter', 'dragover'].forEach(name => $('dropzone').addEventListener(name, event => {
  event.preventDefault(); $('dropzone').classList.add('dragover');
}));
['dragleave', 'drop'].forEach(name => $('dropzone').addEventListener(name, event => {
  event.preventDefault(); $('dropzone').classList.remove('dragover');
}));
$('dropzone').addEventListener('drop', event => loadFile(event.dataTransfer.files[0]));
$('sample').addEventListener('click', async () => {
  if (state.working) return;
  try {
    const response = await fetch('/api/sample');
    if (!response.ok) throw new Error(await responseError(response));
    await loadFile(new File([await response.blob()], 'sample_bom.xlsx', {type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}));
  } catch (e) { error(e.message); }
});
$('sheet').addEventListener('change', async () => {
  clearError(); clearBOM();
  const sheet = state.sheets.find(s => s.name === $('sheet').value);
  $('header-row').value = sheet.header_row;
    renderMapping(sheet.headers, sheet.mapping, sheet.locked);
});
$('header-row').addEventListener('input', clearBOM);
$('headers').addEventListener('click', async () => {
  if (state.working) return;
  clearError(); clearBOM(); busy(true, '열을 다시 읽고 있습니다');
  try {
    const data = await api('/api/headers', {method: 'POST', body: sheetForm()});
    renderMapping(data.headers, data.mapping, data.locked);
  } catch (e) { error(e.message); }
  finally { busy(false); }
});
$('preview').addEventListener('click', async () => {
  if (state.working) return;
  clearError(); busy(true, 'BOM 데이터를 확인하고 있습니다');
  try { await loadPreview(); } catch (e) { error(e.message); }
  finally { busy(false); }
});
$('kerf').addEventListener('input', revalidate);
['splice-allowance', 'reuse-min'].forEach(id => $(id).addEventListener('input', revalidate));
$('enable-splice').addEventListener('change', revalidate);
['splice-approved', 'weight-basis', 'project-name', 'project-section', 'report-date'].forEach(id => $(id).addEventListener('change', clearResults));
$('time-limit').addEventListener('input', clearResults);
['transport-max','processing-max'].forEach(id=>$(id).addEventListener('change',revalidate));
$('exclude-invalid').addEventListener('change', () => { clearResults(); updateCalculateButton(); });
$('optimize').addEventListener('click', async () => {
  if (state.working || !state.items.length) return;
  clearError(); clearResults();
  const kerf = $('kerf').value;
  if (kerf.trim() === '' || !Number.isFinite(Number(kerf)) || Number(kerf) < 0 || Number(kerf) > 100) return error('절단날 손실은 0~100mm로 입력해 주세요.');
  busy(true, '더 효율적인 절단 조합을 찾고 있습니다', `최대 ${$('time-limit').value}초 동안 재질·규격별로 계산합니다. 잠시만 기다려 주세요.`);
  try {
    state.result = await api('/api/optimize', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({items: state.items, kerf, time_limit: Number($('time-limit').value), exclude_invalid: $('exclude-invalid').checked, exclusion_token: state.exclusionToken,
        splice_allowance: $('splice-allowance').value, reusable_remnant_min: $('reuse-min').value,
        splice_details_approved: $('splice-approved').checked, enable_splice_planning: $('enable-splice').checked,
        ...manufacturingControls(), proposal_token:state.proposalToken,approved_candidate_ids:[...state.approvedCandidates],
        import_audit: state.importAudit, weight_basis: $('weight-basis').value, project_name: $('project-name').value, project_section: $('project-section').value, source_filename: state.file?.name || '', ...($('report-date').value ? {report_date: $('report-date').value} : {})})});
    renderResult();
    $('results-section').scrollIntoView({behavior: 'smooth', block: 'start'});
  } catch (e) { if (e.data?.issues) applyValidation(e.data); error(e.message); }
  finally { busy(false); }
});
function metric(id, value, unit) { $(id).innerHTML = `${fmt(value)}<em>${esc(unit)}</em>`; }
function renderResult() {
  const result = state.result, s = result.summary, report = result.report;
  $('input-details').open = false;
  $('result-empty').hidden = true;
  $('result-content').hidden = false;
  $('exports').hidden = false;
  $('result-badge').textContent = (s.optimal ? '현재 확정 수요·승인 조건 내 최적해' : '실행 가능 해 · 최적해 미확정') + (s.pending_piece_count ? ` · 제작 미확정 ${fmt(s.pending_piece_count)}개` : '');
  $('step3').classList.add('current');
  metric('metric-bars', s.bar_count, '본');
  metric('metric-loss', s.loss_rate, '%');
  metric('metric-remnant', s.total_remnant / 1000, 'm');
  metric('metric-pieces', s.piece_count, '개');
  metric('metric-order-length', s.total_new_stock_length ?? s.total_stock_length, 'mm');
  metric('metric-cut-length', s.total_cut_length ?? s.total_parts_length, 'mm');
  $('metric-groups').textContent = `${s.group_count}개 재질·규격 그룹`;
  $('metric-time').textContent = `${s.elapsed_seconds}초 소요 · 수량 검증 완료`;
  $('orders-count').textContent = result.orders.filter(o=>(o.cutting_group || 'GENERAL')==='GENERAL').length;
  $('patterns-count').textContent = result.patterns.filter(p=>(p.cutting_group || 'GENERAL')==='GENERAL').length;
  $('bk-orders-count').textContent = result.orders.filter(o=>o.cutting_group==='BK').length;
  $('bk-patterns-count').textContent = result.patterns.filter(p=>p.cutting_group==='BK').length;
  $('physical-count').textContent = `제작 절편 ${fmt(report.output_piece_count)}개`;
  applyReportLayout($('orders-table'), report.material_layout);
  $('orders-head').innerHTML = '<tr>' + report.material_columns.map(c => `<th>${esc(c.label)}</th>`).join('') + '</tr>';
  $('bk-summary').hidden=!report.has_bk;
  $('bk-summary-body').innerHTML=(report.cutting_group_summaries || []).map(r=>`<tr><td>${esc(r.label)}</td>${['bar_count','new_stock_length','combined_length','remnant','loss_rate','required_quantity','confirmed_quantity','pending_quantity'].map(k=>`<td class="numeric">${fmt(r[k])}</td>`).join('')}</tr>`).join('');
  renderSplices(result);
  renderManufacturing(result);
  const meta = result.report_metadata || {};
  for (const [id,title] of [['materials-project-header','원자재 물량 집계표'], ['combinations-project-header','조합 리스트']]) {
    $(id).innerHTML = `<h2>${title}</h2><div><span>[공 사 명] ${esc(meta.project_name || '')}</span><span>[날 짜] ${esc(meta.report_date || '')}</span></div><div><span>[공사구분] ${esc(meta.project_section || '')}</span><span>[파일명] ${esc(meta.source_filename || '')}</span></div>`;
  }
  $('quantity-body').innerHTML = report.reconciliation.map(r => `<tr><td>${r.row}</td><td>${esc(r.title)}</td><td>${esc(r.spec)}</td><td>${r.required_quantity}</td><td>${r.planned_quantity}</td><td>${r.excluded_quantity}</td><td>${r.pending_quantity || 0}</td><td>${r.component_quantity}</td><td>${esc(r.status)}</td></tr>`).join('');
  $('part-mark-details').hidden = !report.part_mark_reconciliation?.length;
  $('part-mark-body').innerHTML = (report.part_mark_reconciliation || []).map(r => `<tr><td>${esc(r.title)}</td><td>${esc(r.material)}</td><td>${esc(r.spec)}</td><td class="numeric">${r.required_quantity}</td><td class="numeric">${r.planned_quantity}</td><td class="numeric">${r.excluded_quantity}</td><td class="numeric">${r.pending_quantity || 0}</td><td>${esc(r.status)}</td></tr>`).join('');

  const stockLengths = Object.entries(result.settings.stock_lengths_by_type)
    .map(([kind, lengths]) => `${kind} ${stockLengthLabel(kind, lengths)}`).join(' / ');
  const hBeamExtra = result.settings.h_beam_extra_length;
  $('result-settings').textContent = [stockLengths,
    hBeamExtra == null ? '' : `신규 H빔 사용 가능 길이 = 발주 길이 + ${fmt(hBeamExtra)}mm`,
    `날 손실 ${fmt(result.settings.kerf)}mm/개`, `총 날 손실 ${fmt(s.total_kerf_loss)}mm`].filter(Boolean).join(' · ');
  $('solver-status').innerHTML = result.statuses.map(r => `<li>${esc(r.material)} / ${esc(r.spec)} — ${esc(r.detail)}</li>`).join('');
  $('excluded-summary').textContent = result.manufacturing ? `원본 ${fmt(s.input_piece_count)}개 = 제작 확정 ${fmt(s.piece_count)}개 + 미확정 ${fmt(s.pending_piece_count)}개. 미확정 부재는 위 목록에 보존했습니다.` : result.excluded.length ? `${result.excluded.length}행 · ${fmt(s.excluded_piece_count)}개 제외 / 입력 ${fmt(s.input_piece_count)}개 = 생산 ${fmt(s.piece_count)}개 + 제외 ${fmt(s.excluded_piece_count)}개.` : '계산 제외 부재 없음';
  $('excluded-body').innerHTML = issueRows(result.excluded);
  renderImportExclusions('import-results', 'import-results-body', 'import-results-summary', result.import_audit);
  if (s.total_splice_allowance) $('result-settings').textContent += ` · 이음 여유 합계 ${fmt(s.total_splice_allowance)}mm · 이음 여유 포함 순 로스율 ${fmt(s.net_loss_rate)}%`;
  selectTab(report.has_bk ? 'bk-patterns' : 'patterns');
}
function reportCell(value) {
  return value === null || value === undefined ? '' : typeof value === 'number' ? fmt(value) : esc(value);
}
function fixedCellHTML(value, key, attributes = '') {
  const alignment = key === 'remarks' ? 'remarks' : typeof value === 'number' ? 'numeric' : ['소 계', '합 계'].includes(value) ? 'centered' : '';
  return `<td class="${alignment}" ${attributes}><span class="cell-text" title="${esc(value ?? '')}">${reportCell(value)}</span></td>`;
}
function applyReportLayout(table, layout) {
  table.style.setProperty('--report-row-height', `${layout.row_height * 4 / 3}px`);
  table.style.setProperty('--report-header-height', `${layout.header_height * 4 / 3}px`);
  table.style.setProperty('--report-font-size', `${layout.font_size * 4 / 3}px`);
  table.style.minWidth = `${layout.screen_width}px`;
  const total = layout.widths.reduce((sum, width) => sum + width, 0);
  const html = `<colgroup>${layout.widths.map(width => `<col style="width:${100 * width / total}%">`).join('')}</colgroup>`;
  table.querySelector('colgroup')?.remove();
  table.insertAdjacentHTML('afterbegin', html);
}
function combinationGroupHTML(group, columns, hasBK = false) {
  const inventory=group.patterns.filter(p=>p.inventory_id).map(p=>`${p.number}=${p.inventory_id}`).join(' / ');
  const approved=group.patterns.filter(p=>p.approval_id).map(p=>p.number).join(', ');
  const direct=group.patterns.some(p=>p.direct_order) ? '　 [BOM 길이 직접 발주]' : '';
  const partition=group.cutting_group==='BK' ? '[BK 전용 구역] ' : hasBK ? '[거더·일반 부재] ' : '';
  const heading = partition+`[재질] ${esc(group.material)}　 [규격] ${esc(group.spec)}　 [단위중량]`+direct+(inventory ? `　 [재고 패턴] ${esc(inventory)}` : '')+(approved ? `　 [승인 패턴] ${approved}` : '')+(group.pending_quantity ? `　 [미확정] ${fmt(group.pending_quantity)}개` : '');
  const bodies = group.patterns.map(pattern => {
    const rows = pattern.rows.map((row, index) => {
      const common = index ? '' : columns.slice(0, 6).map(c => fixedCellHTML(pattern[c.key], c.key, `rowspan="${pattern.rows.length}"`)).join('');
      const length = row.length_start ? ['length', 'split_count'].map(key => fixedCellHTML(row[key], key, `rowspan="${row.length_rowspan}"`)).join('') : '';
      return `<tr>${common}${length}<td class="numeric output-quantity" data-quantity="${row.total_quantity}"><span class="cell-text">${fmt(row.total_quantity)}</span></td>${fixedCellHTML(row.total_weight, 'total_weight')}${fixedCellHTML(row.remarks, 'remarks')}</tr>`;
    }).join('');
    return `<tbody class="pattern-rows" data-pattern="${esc(pattern.id)}">${rows}</tbody>`;
  }).join('');
  return `<section class="combo-group" data-cutting-group="${group.cutting_group || 'GENERAL'}"><h3>${heading}</h3><div class="table-scroll"><table class="report-table fixed-report combination-table"><thead><tr>${columns.map(c => `<th>${esc(c.label)}</th>`).join('')}</tr></thead>${bodies}<tfoot><tr class="grand_total">${columns.map(c => fixedCellHTML(group.total[c.key], c.key)).join('')}</tr></tfoot></table></div></section>`;
}
function renderSplices(result) {
  const assemblies = result.splices || [];
  $('fabrication-status').hidden = !assemblies.length;
  if (!assemblies.length) { $('splice-results').replaceChildren(); return; }
  const summary = result.splice_summary;
  const status = summary.review_required ? '검토 필요 · 이음 위치·연결 상세 승인 전 제작 확정 아님' : '이음 위치·연결 상세: 사용자 승인 입력됨';
  $('fabrication-status').textContent = `${status} / 통재 ${summary.whole_stock_bars}본 / 잔재 연결재 ${summary.reused_connectors}개 / 연결재 추가 발주 ${summary.extra_connector_stock_bars}본 / 이음 여유 ${fmt(result.settings.splice_allowance)}mm/이음 (날 손실 별도).`;
  $('splice-results').innerHTML = `<h3>이음 제작 검토 · ${esc(status)}</h3><div class="table-scroll"><table class="report-table"><thead><tr><th>원본 행</th><th>부재 번호</th><th>규격</th><th>완성 길이</th><th>수량</th><th>본재 길이</th><th>연결재 길이</th><th>통재 본수/부재</th><th>이음 수/부재</th><th>상태</th></tr></thead><tbody>${assemblies.map(a => `<tr><td>${a.row || ''}</td><td>${esc(a.title)}</td><td>${esc(a.spec)}</td><td>${fmt(a.finished_length)}</td><td>${a.quantity}</td><td>${fmt(a.base_length)}</td><td>${fmt(a.connector_length)}</td><td>${a.whole_bars_per_part}</td><td>${a.joint_count}</td><td>${esc(a.status)}</td></tr>`).join('')}</tbody></table></div>`;
}
function selectTab(name) {
  for (const tab of ['bk-patterns','bk-orders','patterns','orders']) {
    $(`tab-${tab}`).classList.toggle('active', tab === name);
    $(`tab-${tab}`).setAttribute('aria-selected', String(tab === name));
  }
  const materials=name.endsWith('orders'),partition=name.startsWith('bk-')?'BK':'GENERAL';
  $('orders-view').hidden=!materials;$('patterns-view').hidden=materials;
  $('orders-view').setAttribute('aria-labelledby',materials?`tab-${name}`:'tab-orders');
  $('patterns-view').setAttribute('aria-labelledby',materials?'tab-patterns':`tab-${name}`);
  if (!state.result)return;
  const report=state.result.report,view=report.partition_reports[partition],label=partition==='BK'?'BK':'거더';
  $('orders-body').innerHTML=view.material_display_rows.map(row=>`<tr class="${row.kind}" data-cutting-group="${partition}">${report.material_columns.map(c=>fixedCellHTML(row[c.key],c.key)).join('')}</tr>`).join('');
  $('patterns-list').innerHTML=view.combination_groups.map(group=>combinationGroupHTML(group,report.combination_columns,report.has_bk)).join('') || `<p class="table-foot">${label} 확정 절단 조합이 없습니다. 미확정 수량은 위 목록에서 확인하세요.</p>`;
  document.querySelectorAll('.combination-table').forEach(table=>applyReportLayout(table,report.combination_layout));
  $('materials-project-header').querySelector('h2').textContent=`${label} 원자재 · 원자재 물량 집계표`;
  $('combinations-project-header').querySelector('h2').textContent=`${label} 조합 · 조합 리스트`;
}
['bk-patterns','bk-orders','patterns','orders'].forEach(name=>$(`tab-${name}`).addEventListener('click',()=>selectTab(name)));
document.querySelectorAll('[data-format]').forEach(button => button.addEventListener('click', async () => {
  if (!state.result || state.working) return;
  clearError();
  const section=$('pdf-section').value;
  const format=button.dataset.format==='pdf' && section==='four'?'pdfzip':button.dataset.format;
  busy(true, `${format === 'pdfzip' ? 'PDF 4개' : format==='pdf'?'PDF':'엑셀'} 파일을 준비하고 있습니다`);
  try {
    const response = await fetch(`/api/results/${state.result.job_id}.${format}?paper_size=${$('paper-size').value}&orientation=${$('paper-orientation').value}&section=${section==='four'?'all':section}`);
    if (!response.ok) throw new Error(await responseError(response));
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement('a');
    link.href=url;link.download=format==='pdfzip'?'STEELPLAN_PDF_4개.zip':format==='pdf' && section!=='all'?`CP_${section}.pdf`:`steel_cutting_plan.${format}`;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  } catch (e) { error(e.message); }
  finally { busy(false); }
}));

function issueRows(issues) {
  return issues.map(e => `<tr><td>${e.row}</td><td>${esc(e.title || '—')}</td><td>${esc(e.material_type)}</td><td>${esc(e.spec)}</td><td class="numeric">${fmt(e.length)}</td><td>${fmt(e.quantity)}</td><td>${e.allowed_lengths.map(fmt).join(', ') || '—'}</td><td>${esc(e.code === 'STOCK_LENGTH_EXCEEDED' ? '발주 길이 초과' : e.reason)}</td></tr>`).join('');
}
function renderImportExclusions(sectionId, bodyId, summaryId, audit) {
  $(sectionId).hidden = !audit;
  if (!audit) { $(bodyId).replaceChildren(); return; }
  const entries = audit.exclusions || [], counts = {};
  entries.forEach(e => counts[e.code] = (counts[e.code] || 0) + 1);
  $(summaryId).textContent = `TS BOM LIST만 사용 · 헤더 ${audit.header_row}행 · ` +
    `다른 시트 ${counts.SHEET_NOT_SELECTED || 0}개 / 대상 외 자재 ${counts.OUTSIDE_PROFILE_SCOPE || 0}행 / 조립 요약 ${counts.ASSEMBLY_SUMMARY || 0}행 / 소계·합계 ${counts.SUBTOTAL || 0}행. 조립 요약 수량은 상세 부재 수량에 다시 더하지 않습니다.`;
  $(bodyId).innerHTML = entries.map(e => `<tr><td>${esc(e.sheet)}</td><td>${e.row ?? ''}</td><td>${esc(e.assembly_mark)}</td><td>${esc(e.title)}</td><td>${esc(e.material)}</td><td>${esc(e.spec)}</td><td>${esc(e.length)}</td><td>${esc(e.quantity)}</td><td>${esc(e.reason)}</td></tr>`).join('');
}
function manufacturingControls() {
  const remnant_inventory=[...$('inventory-body').querySelectorAll('tr')].map(row=>({
    id:row.querySelector('[data-inventory="id"]').value,
    material:row.querySelector('[data-inventory="material"]').value,
    spec:row.querySelector('[data-inventory="spec"]').value,
    length:row.querySelector('[data-inventory="length"]').value,
    quantity:Number(row.querySelector('[data-inventory="quantity"]').value),
    cutting_group:row.querySelector('[data-inventory="cutting_group"]').value,
    confirmed:row.querySelector('[data-inventory="confirmed"]').checked
  }));
  return {remnant_inventory,transport_max_length:$('transport-max').value || null,processing_max_length:$('processing-max').value || null};
}
$('add-inventory').addEventListener('click',()=>{
  const tr=document.createElement('tr');
  tr.innerHTML=['id','material','spec','length','quantity'].map(key=>`<td><input data-inventory="${key}" aria-label="잔재 ${key}" type="${['length','quantity'].includes(key)?'number':'text'}" ${key==='quantity'?'min="1" step="1"':'step="0.001"'}></td>`).join('')+'<td><select data-inventory="cutting_group" aria-label="잔재 절단 그룹"><option value="GENERAL">일반 부재</option><option value="BK">BK 전용</option></select></td><td><input data-inventory="confirmed" aria-label="실제 재고 확인" type="checkbox"></td><td><button type="button" class="text-button">삭제</button></td>';
  tr.querySelector('button').addEventListener('click',()=>{tr.remove();revalidate();});
  tr.addEventListener('change',revalidate);$('inventory-body').append(tr);
  clearResults();state.approvedCandidates.clear();state.validationVersion++;state.validationPending=true;
  if (state.items.length) {$('optimize').disabled=true;$('calculate-hint').textContent='추가한 잔재 정보를 입력해 주세요.';}
});
const markOf = row=>[row.assembly_mark,row.title].filter(Boolean).join('_');
function pendingRows(rows) {
  return rows.map(r=>`<tr><td>${r.row}</td><td>${esc(markOf(r))}</td><td>${esc(r.spec)}</td><td class="numeric">${fmt(r.length)}</td><td class="numeric">${r.quantity}</td><td>${esc(r.reason)}</td></tr>`).join('');
}
function renderReview(data) {
  const candidates=data.candidate_reviews || [],pending=data.pending_reviews || [];
  $('review-panel').hidden=!(candidates.length || pending.length);
  $('review-pending-body').innerHTML=pendingRows(pending);
  $('candidate-list').innerHTML=candidates.map(c=>{
    const isCut=c.kind==='SHORT_REMNANT_PATTERN';
    const details=isCut ? `${c.cut_pattern.map(p=>`${fmt(p.length)}mm ${p.quantity}개/본`).join(' + ')} / ${c.bar_count}본 / 잔철 ${fmt(c.remnant)}mm` : `본재 ${fmt(c.base_length)}mm + 연결재 ${fmt(c.connector_length)}mm − 이음 여유 ${fmt(c.allowance)}mm / 재고 ${c.inventory_id ? esc(c.inventory_id)+' ('+fmt(c.inventory_length)+'mm)' : '미확인'}`;
    const marks=isCut ? c.members.map(markOf).join(', ') : markOf(c);
    return `<label class="candidate-row"><input type="checkbox" data-candidate-id="${c.id}" ${c.eligible_for_approval?'':'disabled'} ${state.approvedCandidates.has(c.id)?'checked':''}><span><strong>${isCut?'잔재 예외 조합 승인':'이음 위치·연결 상세 승인'} · ${esc(c.material)} / ${esc(c.spec)}</strong><br>${esc(marks)} · 대상 ${c.quantity}개<br>${details}<br><small>${esc(c.reason)}</small></span></label>`;
  }).join('');
  $('candidate-list').querySelectorAll('[data-candidate-id]').forEach(input=>input.addEventListener('change',()=>{
    if(input.checked)state.approvedCandidates.add(input.dataset.candidateId);else state.approvedCandidates.delete(input.dataset.candidateId);
    clearResults();
  }));
}
function renderManufacturing(result) {
  const m=result.manufacturing;
  $('manufacturing-results').hidden=!m;
  if (!m)return;
  $('comparison-body').innerHTML=result.comparison.map(r=>`<tr><td>${esc(r.label)}</td>${['bar_count','total_new_stock_length','inventory_used_length','loss_rate','confirmed_quantity','pending_quantity','max_stock_length'].map(k=>`<td class="numeric">${fmt(r[k])}</td>`).join('')}</tr>`).join('');
  $('pending-results-body').innerHTML=pendingRows(result.pending || []);
  const used=result.inventory_usage.map(r=>`${r.id}: ${r.used_quantity}본 / 절단 사용 ${fmt(r.used_length)}mm / 사용 후 잔재 ${fmt(r.remnant)}mm`).join(' · ');
  $('manufacturing-summary').textContent=`확정 신규발주 ${fmt(result.summary.total_new_stock_length)}mm. ${used || '확인 보유 잔재 사용 없음'}. 운송 상한 ${m.transport_max_length ? fmt(m.transport_max_length)+'mm':'추가 상한 미입력'}, 가공 상한 ${m.processing_max_length ? fmt(m.processing_max_length)+'mm':'추가 상한 미입력'}.`;
  $('fabrication-status').hidden=false;
  $('fabrication-status').textContent=`제작 확정 ${result.summary.piece_count}개 / 제작·발주 미확정 ${result.summary.pending_piece_count}개. 이음 ${m.approved_splices.length}건 및 승인 잔재 예외만 확정 계획에 반영했습니다.`;
}
function applyValidation(data) {
  state.validationPending = false;
  state.exclusionToken = data.exclusion_token;
  state.issues = data.issues || [];
  if (data.proposal_token) {
    if (state.proposalToken!==data.proposal_token) state.approvedCandidates.clear();
    state.proposalToken=data.proposal_token;
    renderReview(data);
  }
  const splices = data.splice_candidates || [];
  $('splice-preview').hidden = !splices.length;
  $('splice-preview-text').textContent = splices.map(i => `${i.source_row || ''}행 ${i.title || ''} / ${i.spec} / ${fmt(i.length)}mm × ${i.quantity}개`).join(' · ') + ' — 통재 본재와 연결재를 확인한 뒤 승인하세요.';
  state.eligibleRows = data.eligible_rows ?? state.items.length - state.issues.length;
  $('exclude-invalid').checked = false;
  $('issues-section').hidden = !state.issues.length;
  $('issues-count').textContent = `${state.issues.length}행 · ${fmt(state.issues.reduce((n, e) => n + e.quantity, 0))}개`;
  $('issues-body').innerHTML = issueRows(state.issues);
  updateCalculateButton();
}
function updateCalculateButton() {
  const allowed = state.items.length && state.eligibleRows > 0 && !state.validationPending && (!state.issues.length || $('exclude-invalid').checked);
  $('optimize').disabled = !allowed;
  $('calculate-hint').textContent = !state.items.length ? 'BOM 데이터를 먼저 불러와 주세요.' : state.validationPending ? '조건을 다시 확인하고 있습니다.' : state.eligibleRows === 0 ? '계산 가능한 정상 부재가 없습니다. 예외 목록을 확인해 주세요.' : state.issues.length && !$('exclude-invalid').checked ? '예외 목록을 확인한 뒤 제외 여부를 선택해 주세요.' : `${state.eligibleRows}개 정상 행 준비 완료${state.issues.length ? ` · 예외 ${state.issues.length}행 제외 선택` : ''}`;
}
async function revalidate() {
  clearResults();
  state.approvedCandidates.clear();
  if (!state.items.length) return;
  const version = ++state.validationVersion;
  state.validationPending = true;
  $('exclude-invalid').checked = false;
  updateCalculateButton();
  try {
    const data = await api('/api/validate', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({items: state.items, ...manufacturingControls(), import_audit: state.importAudit, kerf: $('kerf').value, splice_allowance: $('splice-allowance').value, reusable_remnant_min: $('reuse-min').value, enable_splice_planning: $('enable-splice').checked})});
    if (version !== state.validationVersion) return;
    state.validationPending = false;
    applyValidation(data);
  } catch (e) {
    if (version === state.validationVersion) { $('optimize').disabled = true; error(e.message); }
  }
}
const directOrderKinds = new Set(['각파이프', 'C형강']);
function stockLengthLabel(kind, lengths) {
  if (lengths.length) return lengths.map(fmt).join(' / ') + ' mm';
  return directOrderKinds.has(kind) ? 'BOM 길이 직접 발주' : '미설정 · 관리자 입력 필요';
}
function renderSettings(settings) {
  const entries = Object.entries(settings.stock_lengths_by_type);
  $('stock-summary').innerHTML = entries.map(([kind, lengths]) => `<div><strong>${esc(kind)}</strong><span>${esc(stockLengthLabel(kind, lengths))}</span></div>`).join('');
  $('stock-editors').replaceChildren();
  $('h-beam-extra-length').value = settings.h_beam_extra_length;
  for (const [kind, lengths] of entries) {
    const label = document.createElement('label'); label.className = 'field-label'; label.textContent = kind;
    const input = document.createElement('input'); input.dataset.materialType = kind;
    input.value = lengths.join(', ');
    input.setAttribute('aria-label', `${kind} 발주 길이`);
    if (kind === 'T바') input.placeholder = '승인된 발주 길이 입력 (기본값 없음)';
    if (directOrderKinds.has(kind)) { input.readOnly = true; input.placeholder = 'BOM 길이 직접 발주'; }
    if (kind === 'H빔') { input.readOnly = true; input.title = '8000~16000mm, 1000mm 단위'; }
    if (kind === '앵글') { input.readOnly = true; input.title = '10000mm 고정'; }
    label.append(input); $('stock-editors').append(label);
  }
}
$('save-settings').addEventListener('click', async () => {
  if (state.working) return;
  const hBeamExtra = $('h-beam-extra-length');
  if (!hBeamExtra.reportValidity()) return;
  clearError(); busy(true, '발주 조건을 저장하고 있습니다');
  try {
    const stock_lengths_by_type = {};
    document.querySelectorAll('[data-material-type]').forEach(input => {
      stock_lengths_by_type[input.dataset.materialType] = input.value.split(/[,;\s]+/).filter(Boolean);
    });
    const saved = await api('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json', 'X-Admin-Password': $('admin-password').value}, body: JSON.stringify({stock_lengths_by_type, h_beam_extra_length: hBeamExtra.value})});
    $('admin-password').value = '';
    renderSettings(saved);
    $('settings-status').textContent = '저장 완료 · 서버를 재시작해도 유지됩니다.';
    await revalidate();
  } catch (e) { error(e.message); }
  finally { busy(false); }
});
api('/api/settings').then(renderSettings).catch(e => error(e.message));

$('report-date').value = new Intl.DateTimeFormat('sv-SE', {timeZone:'Asia/Seoul'}).format(new Date());
