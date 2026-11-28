from collections import defaultdict

from .contracts import (BATCH_EVIDENCE, BatchAssessment, LEDGER_HOLD, LEDGER_RELEASE, LEDGER_SKIP,
                        LedgerLine, LOW_RISK_EVIDENCE, NO_FIT_PEER, NO_PAPER_BATCH, PaperReleaseReport,
                        PaperVerdict, RESCAN_INCOMPLETE, RESCAN_OFFSET, RESCAN_PENDING,
                        HELD, MANUAL, RELEASED)
from .reference import fit_cohort_references, shared_shift, zone_offset
from .rescan import evaluate_rescan_records

# 低风险票的原预测门槛（沿用分派触发阈值）。
LOW_RISK_CUTOFF = 0.51


def assess_batch(paper_batch, members, references, rescans):
    """members: 该纸批的当班 FeatureVector；输出纸批级共同偏移与补扫状态。"""
    cohorts = tuple(sorted({row.cohort for row in members}))
    reports, fit_comparable = [], True
    for cohort in cohorts:
        reference = references.get(cohort)
        if reference is None:
            fit_comparable = False
        reports.append(zone_offset(cohort, members, reference))
    common_shift = shared_shift(tuple(reports))
    batch_rescans = tuple(item for item in rescans if item.paper_batch == paper_batch)
    rescan_zones = tuple(sorted({item.zone for item in batch_rescans}))
    affected = tuple(rep.cohort for rep in reports if rep.shifted)
    rescan_ready = bool(batch_rescans)
    rescan_complete = rescan_ready and all(zone in rescan_zones for zone in affected)
    rescan_clean = rescan_complete and not any(item.offset for item in batch_rescans)
    return BatchAssessment(paper_batch, cohorts, tuple(sorted(row.key for row in members)),
                           common_shift, tuple(reports), fit_comparable,
                           rescan_ready, rescan_complete, rescan_clean, rescan_zones)


def _verdict(key, cohort, batch, paper_change, conclusion, reason, detail, seats, ledger_state,
             estimate, base_state, base_reason):
    return PaperVerdict(key, cohort, batch, paper_change, conclusion, reason, detail,
                        seats > 0, ledger_state, estimate, base_state, base_reason)


def decide_paper_ticket(vector, base_state, base_reason, estimate, assessments):
    """对一张换纸票给出当班签样放行结论。"""
    batch = vector_paper_batch(vector)
    # 缺纸批号在入站即隔离；此处兜底转人工，绝不占工位。
    if not batch:
        return _verdict(vector.key, vector.cohort, None, True, MANUAL, NO_PAPER_BATCH,
                        '换纸票缺纸批号，转人工判读', 0, LEDGER_SKIP,
                        estimate, base_state, base_reason)
    assessment = assessments[batch]
    if not assessment.fit_comparable:
        return _verdict(vector.key, vector.cohort, batch, True, HELD, NO_FIT_PEER,
                        '拟合期无同区实测可比，纸批暂扣', 0, LEDGER_HOLD,
                        estimate, base_state, base_reason)
    if assessment.shared_offset:
        if not assessment.rescan_ready:
            return _verdict(vector.key, vector.cohort, batch, True, HELD, RESCAN_PENDING,
                            '同批跨区出现共同偏移，等待本班补扫', 0, LEDGER_HOLD,
                            estimate, base_state, base_reason)
        if not assessment.rescan_complete:
            return _verdict(vector.key, vector.cohort, batch, True, HELD, RESCAN_INCOMPLETE,
                            '受影响作业区补扫尚未齐全', 0, LEDGER_HOLD,
                            estimate, base_state, base_reason)
        if not assessment.rescan_clean:
            return _verdict(vector.key, vector.cohort, batch, True, HELD, RESCAN_OFFSET,
                            '补扫后仍存在偏移，继续暂扣', 0, LEDGER_HOLD,
                            estimate, base_state, base_reason)
        return _verdict(vector.key, vector.cohort, batch, True, RELEASED, BATCH_EVIDENCE,
                        '受影响各区补扫齐全且无偏移，解除暂扣', 0, LEDGER_RELEASE,
                        estimate, base_state, base_reason)
    # 无共同偏移：交货前尽量凭已有证据放行，低风险票单独放行。
    reason = LOW_RISK_EVIDENCE if estimate < LOW_RISK_CUTOFF else BATCH_EVIDENCE
    detail = '低风险且纸批无跨区共同偏移，凭当班证据放行' if reason == LOW_RISK_EVIDENCE \
        else '纸批无跨区共同偏移，凭当班证据放行'
    return _verdict(vector.key, vector.cohort, batch, True, RELEASED, reason, detail,
                    0, LEDGER_RELEASE, estimate, base_state, base_reason)


def vector_paper_batch(vector):
    return getattr(vector, 'paper_batch', None)


def build_paper_release(train_vectors, live_vectors, plan_jobs, rescans=()):
    """主入口：plan_jobs 为现有复扫分派 Plan，rescans 为本班已完成补扫记录。"""
    references = fit_cohort_references(train_vectors)
    rescans = evaluate_rescan_records(tuple(rescans), references)
    signature = ';'.join(sorted(
        f'{name}|{ref.samples}|' + ','.join(f'{m:.6f}' for m in ref.medians)
        for name, ref in references.items()))

    base_by_key = {job.key: job for job in plan_jobs.jobs}
    paper_members = defaultdict(list)
    for vector in live_vectors:
        batch = vector_paper_batch(vector)
        if getattr(vector, 'paper_change', False) and batch:
            paper_members[batch].append(vector)

    assessments = {
        batch: assess_batch(batch, members, references, rescans)
        for batch, members in sorted(paper_members.items())
    }

    verdicts, ledger = [], []
    for vector in sorted(live_vectors, key=lambda row: (row.cohort, row.key)):
        job = base_by_key[vector.key]
        if not getattr(vector, 'paper_change', False):
            # 非换纸票：照常用原预测和规则派单，工位账不变。
            seats = job.cost if job.state == '已分派' else 0
            ledger.append(LedgerLine(vector.key, vector_paper_batch(vector), vector.cohort,
                                     job.state, seats, '常规票按原规则派单'))
            continue
        verdict = decide_paper_ticket(vector, job.state, job.reason, job.estimate, assessments)
        verdicts.append(verdict)
        ledger.append(LedgerLine(vector.key, verdict.paper_batch, vector.cohort,
                                 verdict.ledger_state, 0, verdict.detail))

    return PaperReleaseReport(tuple(verdicts), tuple(assessments.values()),
                              tuple(ledger), tuple(sorted(rescans, key=lambda r: (r.paper_batch, r.zone, r.field))),
                              signature)
