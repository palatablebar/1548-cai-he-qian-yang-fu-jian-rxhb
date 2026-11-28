from dataclasses import dataclass

POLICY_VERSION = 'paper_release.20261128.v1'

# 当班签样放行结论
RELEASED = '放行'
HELD = '暂扣'
MANUAL = '转人工'

# 换纸票的工位账处置（不占工位）
LEDGER_SKIP = '换纸转人工'
LEDGER_HOLD = '换纸暂扣'
LEDGER_RELEASE = '随批放行'

# 原因码
NO_PAPER_BATCH = 'PAPER_BATCH_MISSING'          # 换纸票缺纸批号
NO_FIT_PEER = 'FIT_PEER_ABSENT'                 # 拟合期无同区实测可比
SHARED_OFFSET = 'SHARED_CROSS_ZONE_OFFSET'      # 同批跨区共同偏移
RESCAN_PENDING = 'RESCAN_PENDING'               # 补扫未完成
RESCAN_INCOMPLETE = 'RESCAN_ZONE_INCOMPLETE'    # 受影响区补扫未齐
RESCAN_OFFSET = 'RESCAN_STILL_OFFSET'           # 补扫后仍有偏移
LOW_RISK_EVIDENCE = 'LOW_RISK_EVIDENCE'         # 低风险证据放行
BATCH_EVIDENCE = 'BATCH_EVIDENCE_READY'         # 纸批证据齐备放行


@dataclass(frozen=True, slots=True)
class CohortReference:
    """拟合期冻结的单作业区实测基准（中位数与稳健尺度）。"""
    cohort: str
    medians: tuple[float, ...]
    scales: tuple[float, ...]
    samples: int

    def __post_init__(self):
        if self.samples <= 0 or not self.medians or len(self.medians) != len(self.scales):
            raise ValueError('作业区基准需要至少一条拟合实测')
        if any(scale <= 0 for scale in self.scales):
            raise ValueError('作业区尺度必须为正')


@dataclass(frozen=True, slots=True)
class ZoneOffset:
    cohort: str
    sample_count: int
    offsets: tuple[float, ...]
    shifted: bool
    shifted_fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BatchAssessment:
    paper_batch: str
    cohorts: tuple[str, ...]
    tickets: tuple[str, ...]
    shared_offset: bool
    zone_reports: tuple[ZoneOffset, ...]
    fit_comparable: bool
    rescan_ready: bool
    rescan_complete: bool
    rescan_clean: bool
    rescan_zones: tuple[str, ...]

    @property
    def affected_zones(self):
        return tuple(rep.cohort for rep in self.zone_reports if rep.shifted)


@dataclass(frozen=True, slots=True)
class PaperVerdict:
    key: str
    cohort: str
    paper_batch: str | None
    paper_change: bool
    conclusion: str
    reason: str
    detail: str
    occupies_seat: bool
    ledger_state: str
    estimate: float
    base_state: str
    base_reason: str


@dataclass(frozen=True, slots=True)
class LedgerLine:
    key: str
    paper_batch: str | None
    cohort: str
    ledger_state: str
    seats: int
    note: str


@dataclass(frozen=True, slots=True)
class RescanRecord:
    paper_batch: str
    zone: str
    field: str
    before: float
    after: float
    offset: bool


@dataclass(frozen=True, slots=True)
class PaperReleaseReport:
    verdicts: tuple[PaperVerdict, ...]
    batches: tuple[BatchAssessment, ...]
    ledger: tuple[LedgerLine, ...]
    rescans: tuple[RescanRecord, ...]
    reference_signature: str

    def verdict_for(self, key):
        for verdict in self.verdicts:
            if verdict.key == key:
                return verdict
        raise KeyError(key)

    def seats_for(self, key):
        for line in self.ledger:
            if line.key == key:
                return line.seats
        raise KeyError(key)
