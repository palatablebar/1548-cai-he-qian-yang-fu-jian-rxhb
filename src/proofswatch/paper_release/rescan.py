from collections import defaultdict

from ..pigment_context.contracts import RAW_KEYS
from .contracts import RescanRecord


class RescanError(ValueError):
    pass


def _check_readings(readings):
    if not isinstance(readings, dict) or not readings:
        raise RescanError('补扫需要至少一项实测读数')
    unknown = set(readings) - set(RAW_KEYS)
    if unknown:
        raise RescanError(f'补扫字段不被支持: {sorted(unknown)}')
    for name, value in readings.items():
        if type(value) not in (int, float) or isinstance(value, bool):
            raise RescanError(f'补扫读数 {name} 必须是数值')
    return tuple(sorted(readings))


def evaluate_rescan_records(records, references):
    """用冻结的作业区基准核对补扫实测，落出每条补扫是否仍偏移。"""
    evaluated = []
    for record in records:
        reference = references.get(record.zone)
        if reference is None:
            raise RescanError(f'作业区 {record.zone} 缺少拟合基准，无法核对补扫')
        slot = RAW_KEYS.index(record.field)
        normalized = (record.after - reference.medians[slot]) / reference.scales[slot]
        offset = abs(normalized) > 1.0
        evaluated.append(RescanRecord(record.paper_batch, record.zone, record.field,
                                      reference.medians[slot], record.after, offset))
    return tuple(evaluated)


def plan_rescan_seats(report, plan, readings):
    """补扫只用本班余下工位；受影响的每个作业区都要补测同一组字段。"""
    fields = _check_readings(readings)
    remaining = plan.balance
    lines, spent = [], defaultdict(int)
    for assessment in report.batches:
        if not assessment.shared_offset:
            continue
        for zone in assessment.affected_zones:
            need = len(fields)
            if spent[zone] + need > remaining:
                raise RescanError('本班余下工位不足，无法完成受影响区补扫')
            spent[zone] += need
            remaining -= need
            lines.append({'纸批号': assessment.paper_batch, '作业区': zone,
                          '补测字段': fields, '占用工位': need})
    return lines, plan.balance - remaining, remaining


def build_rescan_records(report, plan, readings):
    """把补扫读数落成 RescanRecord（偏移位待重算时用基准判定）。"""
    lines, used, remaining = plan_rescan_seats(report, plan, readings)
    records = tuple(
        RescanRecord(line['纸批号'], line['作业区'], field,
                     float('nan'), float(readings[field]), False)
        for line in lines for field in line['补测字段']
    )
    return records, used, remaining
