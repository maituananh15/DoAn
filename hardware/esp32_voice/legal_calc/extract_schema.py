"""Hợp đồng trích được sinh từ tham số data của các hàm calculate."""
from dataclasses import MISSING, fields, is_dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from types import UnionType
from typing import get_args, get_origin, get_type_hints

from . import (contributions, health_coverage, lump_sum, maternity, occupational_injury, pension,
               pension_shortfall, recovery, retirement_age, sickness, social_pension,
               survivor, unemployment)
from .dates import DateRange

_MODULES = (retirement_age, pension, pension_shortfall, lump_sum, contributions, unemployment,
            health_coverage, sickness, maternity, recovery, survivor, social_pension, occupational_injury)
CALCULATORS = {m.__name__.split('.')[-1]: m.calculate for m in _MODULES}
INPUTS = {name: get_type_hints(fn)['data'] for name, fn in CALCULATORS.items()}

# Các dataclass dùng str cho mã phân loại. Từ vựng trên dây chỉ thu hẹp những trường đó.
_MODES = {
    'retirement_age': ('schedule', 'retirement_month', 'eligibility'),
    'pension': ('rate', 'amount', 'projection', 'adjustment'),
    'pension_shortfall': ('shortfall', 'options', 'amount'),
    'lump_sum': ('amount', 'eligibility', 'year_factors'),
    'contributions': ('rate', 'amount', 'gross', 'duration', 'base_salary', 'household_share'),
    'unemployment': ('eligibility', 'deadline', 'duration', 'amount') + unemployment.RULE_MODES,
    'health_coverage': ('group', 'rate', 'amount', 'route_rate'), 'sickness': ('limit', 'rate', 'amount', 'daily'),
    'maternity': ('leave', 'eligibility', 'amount', 'grant', 'all', 'daily', 'monthly', 'estimate', 'start_window'),
    'recovery': ('limit', 'amount'), 'occupational_injury': ('benefit_type', 'amount'),
    'social_pension': ('eligibility', 'amount', 'local'),
}
_REGIMES = ('compulsory', 'voluntary', 'mixed')
_CODES = {
    'mode': tuple(sorted({mode for modes in _MODES.values() for mode in modes})),
    'sex': ('male', 'female', 'both'), 'regime': _REGIMES, 'scheme': _REGIMES,
    'last_regime': _REGIMES[:2], 'buyback_route': _REGIMES[:2],
    'region': ('I', 'II', 'III', 'IV'), 'last_region': ('I', 'II', 'III', 'IV'),
    'role': ('mother', 'father'), 'elected_parent': ('mother', 'father'),
    'party': ('employee', 'employer', 'both'), 'covered_funds': ('social', 'health', 'unemployment', 'risk'),
    'claim': ('funeral', 'monthly', 'lump_sum', 'recipient_limit', 'funeral_factor', 'monthly_rates'),
    'claim_reason': lump_sum.CLAIM_REASONS,
    'filing_state': ('filed', 'not_filed', 'transferred'),
    'after': ('sickness', 'maternity'), 'tier': ('primary', 'basic', 'deep'),
    'route': ('registered', 'referred', 'emergency', 'temporary_residence', 'self'),
    'event': maternity.BIRTH_EVENTS + maternity.REFERRED_EVENTS,
    'contract_kind': ('short', 'regular'), 'start_basis': ('ordinary', 'application', 'buyback'),
    'wage_kind': ('basis', 'before_limits', 'final'), 'registered_tier': ('primary', 'basic', 'deep'),
    'old_tier': ('district', 'provincial', 'central', 'provincial_equivalent', 'central_equivalent', 'other'),
    'special_route': ('listed_illness', 'protected_inpatient', 'none'),
    'participant_group': ('employee', 'voluntary', 'other', 'military', 'officer', 'police', 'cipher', 'special'),
    'conditions': ('normal', 'listed_hazard', 'hardship_area'),
    'loss_kind': ('ectopic', 'miscarriage', 'abortion', *maternity.FETAL_LOSS_KINDS),
    'other_parent_right': ('none', 'compulsory', 'voluntary', 'both'),
    'deceased_status': ('active', 'reserved', 'pension', 'suspended_pension', 'risk_allowance', 'suspended_risk_allowance'),
    'relation': ('child', 'spouse', 'parent', 'parent_in_law', 'family', 'other'),
    'income_kind': ('none', 'merit', 'pension', 'incapacity', 'monthly_allowance'),
}
_KINDS = {'contributions': contributions.CONTRIBUTION_KINDS, 'sickness': sickness.SICKNESS_KINDS,
          'maternity': maternity.FETAL_LOSS_KINDS}

# Các đích có thể trả riêng một đại lượng luật định mà không kết luận quyền hưởng cá nhân.
RULE_TARGETS = {
    'unemployment': unemployment.RULE_MODES, 'maternity': ('start_window',),
    'survivor': ('recipient_limit', 'funeral_factor', 'monthly_rates'), 'lump_sum': ('year_factors',),
    'health_coverage': ('route_rate',), 'contributions': ('duration', 'base_salary', 'household_share'),
    'sickness': ('limit',), 'occupational_injury': ('benefit_type',),
}


def codes_for(key, op=None):
    if key == 'kind':
        return _KINDS.get(op)
    if key == 'mode' and op:
        return _MODES.get(op)
    if key == 'sex' and op and op != 'retirement_age':
        return ('male', 'female')
    return _CODES.get(key)


@lru_cache(maxsize=None)
def input_fields(cls):
    hints = get_type_hints(cls)
    return {f.name: hints[f.name] for f in fields(cls) if f.init}


FACT_FIELDS = {op: {k: h for k, h in input_fields(cls).items() if k != 'person'} for op, cls in INPUTS.items()}
FIELD_NAMES = frozenset(key for hints in FACT_FIELDS.values() for key in hints)


def object_schema(properties, required=()):
    schema = {'type': 'object', 'properties': properties, 'additionalProperties': False}
    if required:
        schema['required'] = list(required)
    return schema


def alternatives(hint):
    return get_args(hint) if get_origin(hint) is UnionType else (hint,)


def _any(variants):
    distinct = []
    for variant in variants:
        if variant not in distinct:
            distinct.append(variant)
    return distinct[0] if len(distinct) == 1 else {'anyOf': distinct}


def value_schema(key, hint, op=None):
    if get_origin(hint) is UnionType:
        return _any(value_schema(key, h, op) for h in get_args(hint)
                    if not (h is int and Decimal in get_args(hint)))
    if hint in (date, DateRange):
        precision = ('YYYY-MM-DD' if hint is date else 'YYYY hoặc YYYY-MM')
        if key == 'contribution_months':
            precision = 'YYYY-MM hoặc YYYY-MM-DD'
        return {'type': 'string', 'description': precision}
    if get_origin(hint) is tuple:
        return {'type': 'array', 'items': value_schema(key, get_args(hint)[0], op)}
    if is_dataclass(hint):
        properties = {k: value_schema(k, h, op) for k, h in input_fields(hint).items()}
        properties['trich_dan'] = {'type': 'string', 'description': 'Nguyên văn riêng của người/sự kiện này.'}
        return object_schema(properties,
                             [f.name for f in fields(hint) if f.default is MISSING and f.default_factory is MISSING])
    if hint in (int, Decimal):
        out = {'type': 'integer' if hint is int else 'number', 'minimum': 0}
        limit = number_maximum(key)
        if limit is not None:
            out['maximum'] = limit
        return out
    if hint is str and codes_for(key, op):
        return {'type': 'string', 'enum': list(codes_for(key, op))}
    return {'type': {str: 'string', bool: 'boolean', type(None): 'null'}[hint]}


# Các Input phân biệt đơn vị qua tên trường. Đây là đơn vị nhập, không phải tham số luật.
_MONEY_FIELDS = {
    'arrears_amount', 'after_increase_pension',
    'adjusted_average', 'avg_compulsory', 'avg_voluntary', 'avg_insured_wage', 'avg_last_six',
    'chosen_income', 'copay_ytd', 'copay_remaining', 'eligible_cost', 'existing_social_allowance', 'income_vnd',
    'insured_wage', 'insured_wages', 'june_pension', 'last_pension_contribution', 'paid_amount',
    'paid_wages', 'pension_or_monthly_bhxh', 'pension_vnd', 'salary_basis', 'state_support',
    'unemployment_wage', 'last_insured_wage', 'prior_survivor_total',
}
_MONTH_FIELDS = {
    'recent_window_paid', 'total_bb', 'voluntary_or_mixed_12', 'withdrawn_compulsory',
    'withdrawn_voluntary', 'eligible_bb_months_12', 'eligible_bb_months_24',
    'months_pre2014', 'months_since2014',
}


def unit_for(key):
    if key == 'fund_years':
        return 'contribution_years'
    if key in ('household_rank', 'hire_month_number', 'pension_month_index'):
        return 'ordinal'
    if key in _MONEY_FIELDS:
        return 'money'
    if key in ('impairment', 'impairment_pct', 'risk_impairment'):
        return 'percent'
    if key in ('age_on_event', 'age_years'):
        return 'years'
    if 'age' in key and key.endswith('_months'):
        return 'age_months'
    if key in _MONTH_FIELDS or key == 'months' or key.endswith('_months'):
        return 'months'
    if 'days' in key or key in ('workday_fractions', 'overlap_fractions'):
        return 'days'
    if key in ('gestation_weeks', 'weeks'):
        return 'weeks'
    if key == 'rating':
        return 'points'
    return 'count'


def number_maximum(key):
    if unit_for(key) == 'percent':
        return 100
    return {'workday_fractions': 1, 'eligible_bb_months_12': 12, 'eligible_bb_months_24': 24,
            'voluntary_or_mixed_12': 12}.get(key)


def _type_text(schema):
    if 'anyOf' in schema:
        return '|'.join(dict.fromkeys(_type_text(s) for s in schema['anyOf'] if s.get('type') != 'null'))
    kind = schema['type']
    if kind == 'array':
        return '[' + _type_text(schema['items']) + ']'
    if kind == 'object':
        return '{' + ', '.join(k + ':' + _type_text(s) for k, s in schema['properties'].items()) + '}'
    if 'enum' in schema:
        return '|'.join(schema['enum'])
    if kind == 'string' and schema.get('description', '').startswith('YYYY'):
        return 'date(' + schema['description'] + ')'
    if 'maximum' in schema:
        return f"{kind}(0..{schema['maximum']})"
    return kind


FIELD_GUIDE = '\n'.join(op + ' — ' + ', '.join(k + ':' + _type_text(value_schema(k, h, op))
                                               for k, h in hints.items())
                        for op, hints in FACT_FIELDS.items())


# Mảng thưa dùng chung cho hai cổng. Đưa bảng kiểu vào hướng dẫn để giới hạn độ phức tạp của schema.
_TEXT = {'type': 'string'}
_WIRE_FACT = object_schema({'ten': _TEXT, 'gia_tri_json': _TEXT, 'trich_dan': _TEXT},
                           ('ten', 'gia_tri_json', 'trich_dan'))
_FACT_ENVELOPE = {
    'bai_toan': {'type': 'string', 'enum': [*CALCULATORS, 'none']},
    'chu_the': _TEXT, 'du_kien': {'type': 'array', 'items': _WIRE_FACT},
}
EXTRACTION_SCHEMA = object_schema(_FACT_ENVELOPE, _FACT_ENVELOPE)
PLAN_TARGETS = ('quy_dinh', *_CODES['mode'], *_CODES['claim'])
PLAN_SCHEMA = object_schema({
    'dang_ket_qua': {'type': 'string', 'enum': ['quy_tac', 'ho_so'],
                     'description': 'Quy tắc áp dụng cho một nhóm, hay kết quả tính riêng từ dữ kiện của một hồ sơ?'},
    'muc_tieu': {'type': 'string', 'enum': list(PLAN_TARGETS),
                 'description': 'Đầu ra cần trả. Quy tắc, điều kiện hoặc thời hạn chung dùng quy_dinh.'},
    **_FACT_ENVELOPE,
    'truy_van': {'type': 'array', 'items': _TEXT, 'minItems': 1, 'maxItems': 3},
}, ('dang_ket_qua', 'muc_tieu', 'bai_toan', 'chu_the', 'du_kien', 'truy_van'))
