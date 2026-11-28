from statistics import median

from ..pigment_context.contracts import RAW_KEYS
from .contracts import CohortReference, ZoneOffset

# 单字段共同偏移门限：当班中位数相对拟合中位数的绝对位移超过该字段稳健尺度的倍数。
SHIFT_SCALE_LIMIT = 1.0
# 至少两个作业区在同一字段上同时越线，才认定为同批跨区共同偏移。
SHARED_ZONE_MIN = 2


def robust_scale(samples):
    """中位绝对偏差（MAD）：对离群值稳健，又能识别整组同向的共同偏移。"""
    center = median(samples)
    deviations = sorted(abs(point - center) for point in samples)
    spread = median(deviations)
    return spread if spread > 1e-9 else 1.0


def fit_cohort_references(train_vectors):
    """仅采用拟合期、同作业区、字段有实测（非补值）的读数冻结基准。"""
    grouped = {}
    for vector in train_vectors:
        grouped.setdefault(vector.cohort, []).append(vector)
    references = {}
    for cohort, rows in sorted(grouped.items()):
        medians, scales = [], []
        for slot, name in enumerate(RAW_KEYS):
            observed = tuple(row.input_values[slot] for row in rows if name not in row.missing)
            if not observed:
                raise ValueError(f'作业区 {cohort} 的 {name} 在拟合期没有实测，无法冻结基准')
            medians.append(median(observed))
            scales.append(robust_scale(observed))
        references[cohort] = CohortReference(cohort, tuple(medians), tuple(scales), len(rows))
    return references


def zone_offset(cohort, live_vectors, reference):
    """区内读数未变时位移为零；区内实测才参与中位数位移。"""
    offsets, shifted_fields = [], []
    present = [row for row in live_vectors if row.cohort == cohort]
    for slot, name in enumerate(RAW_KEYS):
        observed = tuple(row.input_values[slot] for row in present if name not in row.missing)
        if not observed or reference is None:
            offsets.append(0.0)
            continue
        movement = median(observed) - reference.medians[slot]
        normalized = movement / reference.scales[slot]
        offsets.append(round(normalized, 6))
        if abs(normalized) > SHIFT_SCALE_LIMIT:
            shifted_fields.append(name)
    return ZoneOffset(cohort, len(present), tuple(offsets), bool(shifted_fields), tuple(shifted_fields))


def shared_shift(zone_reports):
    """同批跨区样本在同一字段上共同越线才构成共同偏移。"""
    if len(zone_reports) < SHARED_ZONE_MIN:
        return False
    votes = {}
    for report in zone_reports:
        for field in report.shifted_fields:
            votes[field] = votes.get(field, 0) + 1
    return any(count >= SHARED_ZONE_MIN for count in votes.values())
