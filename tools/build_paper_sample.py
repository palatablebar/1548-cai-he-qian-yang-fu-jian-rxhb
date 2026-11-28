"""生成换纸批样例：在标准样例上追加换纸票，并附本班补扫记录。

运行（工作区根目录）：
    python3 -I tools/build_paper_sample.py
数据文件写入 sample_data/paper_change_sample.json，属于可复算的固定夹具。
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / 'sample_data' / 'print_tickets_sample.json').read_text(encoding='utf-8'))


def ticket(key, cohort, batch, *, cyan, magenta, register, moisture, ink, blocks, change=True):
    return {
        'key': key, 'cohort': cohort, 'day': 92, 'received': 93, 'revision': 1,
        'result_day': None, 'outcome': None, 'observed': True,
        'cyan_shift': cyan, 'magenta_shift': magenta, 'register_um': register,
        'moisture': moisture, 'ink_c': ink, 'image_blocks': blocks,
        'paper_batch': batch, 'paper_change': change,
    }


extra = [
    # PB-REL-1：同批跨两区、读数贴近各区基准（无共同偏移），低风险证据放行。
    ticket('PB-2001', '专色机', 'PB-REL-1', cyan=10, magenta=20, register=84, moisture=68, ink=29, blocks=15),
    ticket('PB-2002', '四色机', 'PB-REL-1', cyan=14, magenta=12, register=70, moisture=70, ink=30, blocks=16),
    # PB-SHIFT-9：同批跨两区，ink_c 共同越线（专色>35、四色>36），触发共同偏移暂扣。
    ticket('PB-2101', '专色机', 'PB-SHIFT-9', cyan=10, magenta=20, register=84, moisture=68, ink=40, blocks=15),
    ticket('PB-2102', '四色机', 'PB-SHIFT-9', cyan=14, magenta=12, register=70, moisture=70, ink=41, blocks=16),
    # PB-NOPEER-3：落在拟合期没有同区实测的临时接管区，无同区可比，暂扣。
    ticket('PB-2201', '临时接管区', 'PB-NOPEER-3', cyan=12, magenta=15, register=70, moisture=68, ink=30, blocks=15),
    # PB-MANUAL-0：换纸票缺纸批号，入站隔离并转人工，不占工位。
    {**ticket('PB-2301', '专色机', 'PB-MANUAL-0', cyan=10, magenta=20, register=84, moisture=68, ink=29, blocks=15),
     'paper_batch': None},
    # 常规票带纸批号但非换纸票：照常按原预测和规则派单。
    ticket('PB-2401', '翻版线', 'PB-TRACK-7', cyan=11, magenta=12, register=55, moisture=70, ink=28, blocks=16, change=False),
]

# 受影响两区（专色机、四色机）补扫 ink_c 回到基准附近，齐全且无偏移即可解除暂扣。
rescans = [
    {'paper_batch': 'PB-SHIFT-9', 'zone': '专色机', 'field': 'ink_c', 'after': 29.0},
    {'paper_batch': 'PB-SHIFT-9', 'zone': '四色机', 'field': 'ink_c', 'after': 30.0},
]

payload = {
    'as_of': BASE['as_of'],
    'records': BASE['records'] + extra,
    'rescans': rescans,
}
out = ROOT / 'sample_data' / 'paper_change_sample.json'
out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('wrote', out, 'records=', len(payload['records']), 'rescans=', len(rescans))
