from decimal import Decimal, InvalidOperation
from datetime import date, datetime, timedelta, timezone
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationInfo, field_validator, model_validator, computed_field

from .materials import DEFAULT_STOCK_LENGTHS, DIRECT_ORDER_TYPES, H_BEAM_ORDER_LENGTHS, compact
from .member_groups import member_group


def millimeters(value) -> Decimal:
    try:
        result = Decimal(re.sub(r'\s+', '', str(value)).replace(',', ''))
    except (InvalidOperation, ValueError):
        raise ValueError('숫자를 입력해 주세요.')
    if not result.is_finite() or result < 0 or result > 100000:
        raise ValueError('길이는 0~100,000mm 범위여야 합니다.')
    if result != result.quantize(Decimal('0.001')):
        raise ValueError('길이는 소수점 셋째 자리까지만 입력할 수 있습니다.')
    return result


class BOMItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    source_format: Literal['legacy', 'ts_bom'] = 'legacy'
    material: str = Field(min_length=1, max_length=100)
    spec: str = Field(min_length=1, max_length=150)
    length: Decimal = Field(gt=0, le=100000)
    quantity: int = Field(gt=0, le=5000, strict=True)
    source_row: int | None = Field(default=None, ge=1, le=10101)
    title: str = Field(default='', max_length=150)
    item_class: str = Field(default='', max_length=150)
    weight: str = Field(default='', max_length=100)
    paint_area: str = Field(default='', max_length=100)
    input_index: int | None = Field(default=None, ge=0, le=999)
    source_sheet: str = Field(default='', max_length=100)
    assembly_mark: str = Field(default='', max_length=150)
    required_inventory_id: str | None = Field(default=None, max_length=100)
    source_cells: dict[Literal['material', 'spec', 'title', 'assembly_mark', 'length', 'quantity'],
                       Annotated[str, StringConstraints(max_length=500, strip_whitespace=False)]] = Field(default_factory=dict)

    @computed_field
    @property
    def cutting_group(self) -> Literal['GENERAL', 'BK']:
        return member_group(self)

    @field_validator('material', 'spec', mode='before')
    @classmethod
    def remove_spaces(cls, value, info: ValidationInfo):
        if info.data.get('source_format') == 'ts_bom' and isinstance(value, str):
            return value.strip()  # Keep the spelling and internal spacing of source identifiers.
        return compact(value) if isinstance(value, str) else value

    @field_validator('material', 'spec', 'title', 'item_class', 'weight', 'paint_area')
    @classmethod
    def validate_text(cls, value):
        if re.search(r'[\x00-\x1f\x7f]', value):
            raise ValueError('재질과 규격에 줄바꿈이나 제어 문자를 사용할 수 없습니다.')
        return value

    @field_validator('length', mode='before')
    @classmethod
    def validate_length(cls, value):
        return millimeters(value)


class ImportExclusion(BaseModel):
    sheet: str = Field(max_length=100)
    row: int | None = Field(default=None, ge=1, le=10101)
    assembly_mark: str = Field(default='', max_length=150)
    title: str = Field(default='', max_length=150)
    material: str = Field(default='', max_length=100)
    spec: str = Field(default='', max_length=150)
    length: str = Field(default='', max_length=100)
    quantity: str = Field(default='', max_length=100)
    code: Literal['SHEET_NOT_SELECTED', 'OUTSIDE_PROFILE_SCOPE', 'ASSEMBLY_SUMMARY', 'SUBTOTAL', 'REPEATED_HEADER']
    reason: str = Field(max_length=250)


class ImportAudit(BaseModel):
    sheet: Literal['TS BOM LIST'] = 'TS BOM LIST'
    header_row: int = Field(ge=1, le=100)
    columns: dict[str, str] = Field(max_length=10)
    exclusions: list[ImportExclusion] = Field(default_factory=list, max_length=10100)
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class RemnantStock(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=100, pattern=r'^[\w가-힣.-]+$')
    material: str = Field(min_length=1, max_length=100)
    spec: str = Field(min_length=1, max_length=150)
    length: Decimal = Field(gt=0, le=100000)
    quantity: int = Field(gt=0, le=5000, strict=True)
    confirmed: bool = Field(default=False, strict=True)
    cutting_group: Literal['GENERAL', 'BK'] = 'GENERAL'

    @field_validator('length', mode='before')
    @classmethod
    def validate_length(cls, value):
        return millimeters(value)


class OptimizeRequest(BaseModel):
    planning_mode: Literal['manufacturing', 'legacy'] = 'manufacturing'
    objective: Literal['total_length', 'bar_count'] = 'total_length'
    items: list[BOMItem] = Field(min_length=1, max_length=1000)
    stock_lengths: list[Decimal] | None = Field(default=None, min_length=1, max_length=20)
    kerf: Decimal = Field(default=Decimal('3'), ge=0, le=100)
    time_limit: int = Field(default=15, ge=1, le=60)
    exclude_invalid: bool = Field(default=False, strict=True)
    exclusion_token: str | None = Field(default=None, min_length=64, max_length=64)
    weight_basis: Literal['unspecified', 'row_total', 'per_piece'] = 'unspecified'
    splice_allowance: Decimal = Field(default=Decimal('5'), ge=0, le=1000)
    reusable_remnant_min: Decimal = Field(default=Decimal('5'), ge=0, le=100000)
    splice_details_approved: bool = Field(default=False, strict=True)
    enable_splice_planning: bool = Field(default=True, strict=True)
    project_name: str = Field(default='', max_length=200)
    project_section: str = Field(default='', max_length=200)
    source_filename: str = Field(default='', max_length=250)
    report_date: date = Field(default_factory=lambda: datetime.now(timezone(timedelta(hours=9))).date())
    import_audit: ImportAudit | None = None
    remnant_inventory: list[RemnantStock] = Field(default_factory=list, max_length=100)
    transport_max_length: Decimal | None = Field(default=None, gt=30, le=100000)
    processing_max_length: Decimal | None = Field(default=None, gt=30, le=100000)
    proposal_token: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')
    approved_candidate_ids: list[str] = Field(default_factory=list, max_length=2000)

    @model_validator(mode='after')
    def unique_inventory(self):
        if len({r.id for r in self.remnant_inventory}) != len(self.remnant_inventory):
            raise ValueError('잔재 재고 ID가 중복되었습니다.')
        if sum(r.quantity for r in self.remnant_inventory) > 5000:
            raise ValueError('잔재 재고는 총 5,000본 이하여야 합니다.')
        if len(set(self.approved_candidate_ids)) != len(self.approved_candidate_ids):
            raise ValueError('중복된 승인 후보가 있습니다.')
        return self

    @field_validator('project_name', 'project_section', 'source_filename')
    @classmethod
    def validate_report_text(cls, value):
        if re.search(r'[\x00-\x1f\x7f]', value):
            raise ValueError('보고서 정보에 줄바꿈이나 제어 문자를 사용할 수 없습니다.')
        return value.strip()

    @field_validator('stock_lengths', mode='before')
    @classmethod
    def validate_stocks(cls, values):
        if values is None:
            return None
        if not isinstance(values, list):
            raise ValueError('발주 길이 목록이 필요합니다.')
        parsed = sorted({millimeters(v) for v in values})
        if not parsed or any(v <= 30 for v in parsed):
            raise ValueError('발주 길이는 30mm보다 커야 합니다.')
        return parsed

    @field_validator('kerf', 'splice_allowance', 'reusable_remnant_min', 'transport_max_length', 'processing_max_length', mode='before')
    @classmethod
    def validate_kerf(cls, value):
        return None if value is None else millimeters(value)


class StockSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    stock_lengths_by_type: dict[str, list[Decimal]]
    h_beam_extra_length: Decimal = Decimal('30')

    @field_validator('h_beam_extra_length', mode='before')
    @classmethod
    def validate_h_beam_extra_length(cls, value):
        return millimeters(value)

    @field_validator('stock_lengths_by_type', mode='before')
    @classmethod
    def validate_lengths(cls, value):
        # Older settings may not have a T-bar entry or an H-beam allowance.
        if isinstance(value, dict) and set(value) == set(DEFAULT_STOCK_LENGTHS) - {'T바'}:
            value = {**value, 'T바': []}
        if not isinstance(value, dict) or set(value) != set(DEFAULT_STOCK_LENGTHS):
            raise ValueError('7개 자재 종류의 발주 조건을 지정해 주세요.')
        result = {}
        for name, lengths in value.items():
            if not isinstance(lengths, list) or len(lengths) > 20:
                raise ValueError(f'{name}: 발주 길이 목록은 최대 20개까지 지정할 수 있습니다.')
            if name in DIRECT_ORDER_TYPES:
                result[name] = []  # Retire previously saved fixed lengths for direct orders.
                continue
            if not lengths and name != 'T바':
                raise ValueError(f'{name}: 발주 길이를 한 개 이상 지정해 주세요.')
            parsed = sorted({millimeters(length) for length in lengths})
            if any(length <= 30 for length in parsed):
                raise ValueError(f'{name}: 발주 길이는 30mm보다 커야 합니다.')
            result[name] = [Decimal(length) for length in H_BEAM_ORDER_LENGTHS] if name == 'H빔' else parsed
        if result['앵글'] != [Decimal('10000')]:
            raise ValueError('앵글 발주 길이는 10000mm 고정입니다.')
        return result
