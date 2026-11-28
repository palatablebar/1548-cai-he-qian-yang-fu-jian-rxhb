import json
import math
from pathlib import Path

import pytest

from proofswatch.pigment_context.contracts import FeatureVector
from proofswatch.pipeline import execute, open_fixture
from proofswatch.print_tickets.service import load_samples, read_assay
from proofswatch.paper_release import (HELD, MANUAL, RELEASED, RescanError, build_paper_release,
                                       build_rescan_records, fit_cohort_references, plan_rescan_seats)
from proofswatch.paper_release.contracts import LedgerLine, RescanRecord
from proofswatch.swatch_rescan.contracts import Job, Plan

FIXTURE = Path(__file__).resolve().parents[1] / 'sample_data' / 'paper_change_sample.json'
FIELDS = ('cyan_shift', 'magenta_shift', 'register_um', 'moisture', 'ink_c', 'image_blocks')


def vector(key, cohort, values, *, batch=None, change=False, missing=()):
    return FeatureVector(key, cohort, 92, tuple(range(5)), tuple(range(5)), missing, (),
                         None, True, tuple(values), batch, change)


def job(key, cohort, estimate=0.1, cost=2):
    return Job(key, cohort, estimate, None, None, cost, '观察', 'BELOW_TRIGGER', '基线观察', 0.5, ())


@pytest.fixture
def trained():
    rows = []
    for cohort in ('甲区', '乙区'):
        for index in range(24):
            rows.append(vector(f'train-{cohort}-{index}', cohort, [10.0] * 6))
    return rows


def plan_for(vectors, capacity=12, balance=10):
    return Plan(tuple(job(v.key, v.cohort) for v in vectors), capacity, balance, ())


def verdict_map(report):
    return {item.key: item for item in report.verdicts}


def test_paper_batch_fields_are_optional_and_normalized(observation):
    plain = read_assay(observation)
    assert plain.paper_batch is None and plain.paper_change is False
    marked = read_assay({**observation, 'paper_change': True, 'paper_batch': 'ＰＢ－１'})
    assert marked.paper_batch == 'PB-1' and marked.paper_change is True


def test_change_ticket_without_batch_is_isolated_and_coded(observation):
    report = load_samples([{**observation, 'paper_change': True}], 96)
    assert report.entries == ()
    assert (report.issues[0].field, report.issues[0].code) == ('paper_batch', 'PAPER_BATCH_REQUIRED')


def test_non_boolean_change_flag_is_isolated(observation):
    report = load_samples([{**observation, 'paper_change': 'true', 'paper_batch': 'PB-1'}], 96)
    assert report.issues[0].code == 'FLAG_REQUIRED'


def test_low_risk_ticket_releases_without_shared_offset(trained):
    live = [vector('L1', '甲区', [10.0] * 6, batch='PB-1', change=True),
            vector('L2', '乙区', [10.0] * 6, batch='PB-1', change=True)]
    report = build_paper_release(trained, live, plan_for(live))
    assert all(v.conclusion == RELEASED for v in report.verdicts)
    assert all(not v.occupies_seat for v in report.verdicts)
    assert {line.ledger_state for line in report.ledger} == {'随批放行'}


def test_cross_zone_common_offset_holds_low_risk_tickets(trained):
    # 两区 ink_c（第 5 列）同向跳到 40，超过各自 MAD 尺度，构成共同偏移。
    live = [vector('L1', '甲区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True),
            vector('L2', '乙区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True)]
    report = build_paper_release(trained, live, plan_for(live))
    assessment = report.batches[0]
    assert assessment.shared_offset and set(assessment.affected_zones) == {'甲区', '乙区'}
    assert all(v.conclusion == HELD and v.reason == 'RESCAN_PENDING' for v in report.verdicts)


def test_single_zone_offset_is_not_shared_and_still_releases(trained):
    live = [vector('L1', '甲区', [10, 10, 10, 10, 40, 10], batch='PB-8', change=True),
            vector('L2', '乙区', [10.0] * 6, batch='PB-8', change=True)]
    report = build_paper_release(trained, live, plan_for(live))
    assert report.batches[0].shared_offset is False
    assert all(v.conclusion == RELEASED for v in report.verdicts)


def test_other_batch_readings_do_not_pollute_batch_median(trained):
    # PB-CLEAN 在甲区读数正常；同区另一纸批 PB-NOISE 同向偏高，不得把 PB-CLEAN 判成偏移。
    clean = [vector('C1', '甲区', [10.0] * 6, batch='PB-CLEAN', change=True),
             vector('C2', '乙区', [10.0] * 6, batch='PB-CLEAN', change=True)]
    noise = [vector('N1', '甲区', [10, 10, 10, 10, 40, 10], batch='PB-NOISE', change=True)]
    live = clean + noise
    report = build_paper_release(trained, live, plan_for(live))
    by_batch = {b.paper_batch: b for b in report.batches}
    assert by_batch['PB-CLEAN'].shared_offset is False
    clean_verdicts = [v for v in report.verdicts if v.paper_batch == 'PB-CLEAN']
    assert all(v.conclusion == RELEASED for v in clean_verdicts)


def test_imputed_fields_do_not_trigger_shared_offset(trained):
    # ink_c 缺测（以拟合中位数补值），即使补值落在基准上也不应被当成实测偏移证据。
    live = [vector('M1', '甲区', [10, 10, 10, 10, 10, 10], batch='PB-M', change=True,
                   missing=('ink_c',)),
            vector('M2', '乙区', [10, 10, 10, 10, 10, 10], batch='PB-M', change=True,
                   missing=('ink_c',))]
    report = build_paper_release(trained, live, plan_for(live))
    assert report.batches[0].shared_offset is False
    assert all(v.conclusion == RELEASED for v in report.verdicts)


def test_cohort_share_change_with_same_readings_keeps_verdict(trained):
    base = [vector('L1', '甲区', [10.0] * 6, batch='PB-1', change=True),
            vector('L2', '乙区', [10.0] * 6, batch='PB-1', change=True)]
    grown = base + [vector('L3', '甲区', [10.0] * 6, batch='PB-1', change=True)]
    first = verdict_map(build_paper_release(trained, base, plan_for(base)))
    second = verdict_map(build_paper_release(trained, grown, plan_for(grown)))
    assert all(first[key].conclusion == second[key].conclusion for key in first)
    assert all(first[key].reason == second[key].reason for key in first)


def test_batch_without_same_zone_fit_peer_is_held(trained):
    live = [vector('L9', '新区', [10.0] * 6, batch='PB-X', change=True)]
    report = build_paper_release(trained, live, plan_for(live))
    verdict = report.verdicts[0]
    assert verdict.conclusion == HELD and verdict.reason == 'FIT_PEER_ABSENT'
    assert verdict.ledger_state == '换纸暂扣' and verdict.occupies_seat is False


def test_partial_rescan_keeps_hold(trained):
    live = [vector('L1', '甲区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True),
            vector('L2', '乙区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True)]
    plan = plan_for(live)
    initial = build_paper_release(trained, live, plan)
    partial = (RescanRecord('PB-9', '甲区', 'ink_c', math.nan, 10.0, False),)
    report = build_paper_release(trained, live, plan, partial)
    assert initial.batches[0].shared_offset
    assert all(v.reason == 'RESCAN_ZONE_INCOMPLETE' for v in report.verdicts)


def test_complete_clean_rescan_releases_hold(trained):
    live = [vector('L1', '甲区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True),
            vector('L2', '乙区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True)]
    plan = plan_for(live)
    rescans = (RescanRecord('PB-9', '甲区', 'ink_c', math.nan, 10.0, False),
               RescanRecord('PB-9', '乙区', 'ink_c', math.nan, 10.0, False))
    report = build_paper_release(trained, live, plan, rescans)
    assert all(v.conclusion == RELEASED and v.reason == 'BATCH_EVIDENCE_READY' for v in report.verdicts)


def test_rescan_still_offset_keeps_hold(trained):
    live = [vector('L1', '甲区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True),
            vector('L2', '乙区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True)]
    plan = plan_for(live)
    rescans = (RescanRecord('PB-9', '甲区', 'ink_c', math.nan, 40.0, False),
               RescanRecord('PB-9', '乙区', 'ink_c', math.nan, 40.0, False))
    report = build_paper_release(trained, live, plan, rescans)
    assert all(v.reason == 'RESCAN_STILL_OFFSET' for v in report.verdicts)


def test_rescan_uses_remaining_seats_only(trained):
    live = [vector('L1', '甲区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True),
            vector('L2', '乙区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True)]
    tight = Plan(tuple(job(v.key, v.cohort) for v in live), 12, 3, ())
    report = build_paper_release(trained, live, tight)
    with pytest.raises(RescanError, match='余下工位'):
        plan_rescan_seats(report, tight, {'ink_c': 10.0, 'moisture': 67.0})
    roomy = Plan(tuple(job(v.key, v.cohort) for v in live), 12, 4, ())
    lines, used, remaining = plan_rescan_seats(build_paper_release(trained, live, roomy),
                                               roomy, {'ink_c': 10.0, 'moisture': 67.0})
    assert used == 4 and remaining == 0 and len(lines) == 2


def test_build_rescan_records_covers_every_affected_zone(trained):
    from proofswatch.paper_release import build_rescan_records
    live = [vector('L1', '甲区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True),
            vector('L2', '乙区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True)]
    plan = Plan(tuple(job(v.key, v.cohort) for v in live), 12, 6, ())
    report = build_paper_release(trained, live, plan)
    records, used, remaining = build_rescan_records(report, plan, {'ink_c': 10.0})
    assert used == 2 and remaining == 4
    assert {record.zone for record in records} == {'甲区', '乙区'}
    assert all(record.paper_batch == 'PB-9' for record in records)


def test_change_tickets_never_consume_seats_but_regular_tickets_keep_ledger(trained):
    live = [vector('P1', '甲区', [10.0] * 6, batch='PB-1', change=True),
            vector('R1', '乙区', [10.0] * 6, change=False)]
    dispatched = Job('R1', '乙区', 0.8, None, None, 2, '已分派', 'ABOVE_TRIGGER', '达到阈值', 0.8, ())
    plan = Plan((job('P1', '甲区'), dispatched), 12, 8, ())
    report = build_paper_release(trained, live, plan)
    seats = {line.key: line.seats for line in report.ledger}
    assert seats['P1'] == 0 and seats['R1'] == 2
    assert report.verdicts[0].ledger_state in {'随批放行', '换纸暂扣', '换纸转人工'}

def test_same_inputs_recompute_identically(trained):
    live = [vector('L1', '甲区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True),
            vector('L2', '乙区', [10, 10, 10, 10, 40, 10], batch='PB-9', change=True)]
    plan = plan_for(live)
    first = build_paper_release(trained, live, plan)
    second = build_paper_release(list(trained), list(live), plan)
    assert first == second


def test_input_order_does_not_move_verdicts_or_ledger(trained):
    live = [vector('L1', '甲区', [10.0] * 6, batch='PB-1', change=True),
            vector('L2', '乙区', [10.0] * 6, batch='PB-1', change=True)]
    forward = build_paper_release(trained, live, plan_for(live))
    backward = build_paper_release(list(reversed(trained)), list(reversed(live)), plan_for(list(reversed(live))))
    assert forward.verdicts == backward.verdicts
    assert forward.ledger == backward.ledger


def test_registration_hold_remains_in_base_disposition(trained):
    live = [vector('H1', '甲区', [10.0] * 6, batch='PB-1', change=True)]
    held_job = Job('H1', '甲区', 0.9, None, None, 2, '暂停', 'REGISTRATION_HOLD', '重新套准', 0.9, ('REGISTRATION_HOLD',))
    plan = Plan((held_job,), 12, 10, ())
    report = build_paper_release(trained, live, plan)
    assert report.verdicts[0].base_reason == 'REGISTRATION_HOLD'
    assert report.verdicts[0].base_state == '暂停'


def test_fixture_end_to_end_covers_every_rule():
    document = json.loads(FIXTURE.read_text(encoding='utf-8'))
    result = execute(document['records'], 12, 'balanced', as_of=document['as_of'])
    verdicts = {row['单号']: row for row in result['paper_release']['verdicts']}
    assert verdicts['PB-2001']['放行结论'] == RELEASED
    assert verdicts['PB-2101']['放行结论'] == HELD
    assert verdicts['PB-2201']['原因码'] == 'FIT_PEER_ABSENT'
    # 缺批号换纸票在入站转人工，不进入当班对象。
    assert 'PB-2301' not in verdicts
    assert result['paper_release']['manual_intake'][0]['原因'] == 'PAPER_BATCH_REQUIRED'
    # 换纸票工位账合计为零，常规票额度仍守恒。
    assert result['paper_release']['paper_seats'] == 0
    used = sum(row['cost'] for row in result['rows'] if row['state'] == '已分派')
    assert used + result['metrics'][-1]['value'] == result['capacity'] == 12


def test_fixture_rescan_releases_shared_offset_batch():
    document = json.loads(FIXTURE.read_text(encoding='utf-8'))
    rescans = tuple(RescanRecord(item['paper_batch'], item['zone'], item['field'],
                                 math.nan, item['after'], False) for item in document['rescans'])
    result = execute(document['records'], 12, 'balanced', as_of=document['as_of'], rescans=rescans)
    verdicts = {row['单号']: row for row in result['paper_release']['verdicts']}
    assert verdicts['PB-2101']['放行结论'] == RELEASED
    assert verdicts['PB-2102']['原因码'] == 'BATCH_EVIDENCE_READY'
    # 无同区基准的纸批不受补扫影响，继续暂扣。
    assert verdicts['PB-2201']['放行结论'] == HELD


def test_preset_sample_without_paper_fields_is_unchanged():
    preset = open_fixture()
    result = execute(preset['records'], 12, 'balanced', as_of=preset['as_of'])
    assert result['paper_release']['verdicts'] == []
    assert result['paper_release']['paper_seats'] == 0
    assert len(result['sections']) == 9
    assert result['paper_release']['paper_seats'] == 0
    assert len(result['sections']) == 9
