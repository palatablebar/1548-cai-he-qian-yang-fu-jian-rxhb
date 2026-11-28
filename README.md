# 彩盒签样复检

印刷质检领班用这套工作台处理印刷色样偏差分类与签样复检。进入工作台可调整本班复核额度，查看每张色样票的预测、命中规则和处置，导出单班可复算记录。

## 本地运行

```sh
docker compose up -d --build
```

访问 `http://127.0.0.1:18647`。样例是可复算的模拟班次，涵盖正常历史、较迟回执、最新冲突版、缺测单和临时分区。换纸批样例 `sample_data/paper_change_sample.json` 覆盖当班签样放行、同批跨区共同偏移暂扣、补扫解除、无同区基准暂扣和缺批号转人工。

```sh
docker compose exec -T app python -m proofswatch.entry evaluate --capacity 8 --strategy focus
docker compose exec -T app python -m proofswatch.entry evaluate --input sample_data/paper_change_sample.json
docker compose exec -T app pytest -q
docker compose down --remove-orphans
```

无 Docker 或未安装 pytest 时，可用标准库运行器跑除 Flask 路由外的全部测试：`python3 -I tools/run_tests.py tests/test_*.py`（HTTP 层仍以 `tests/test_workbench.py` 在 pytest 环境验证）。

[字段和时间窗](docs/SPEC.md) · [模块与回归表](docs/DEPTH.md) · [HTTP 与自备数据](docs/RUNBOOK.md)
