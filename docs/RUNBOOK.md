# PROOF REGISTER运行手册

更换班次或复算派单时使用。先确认 `/health` 返回 `ok`，再检查以下入口和凭证中的 `run_id`。

| 文档或路由 | 用途 |
|---|---|
| `sample_data/print_tickets_sample.json` | 同时提供拟合、校准、回放和当班的样例 |
| `sample_data/paper_change_sample.json` | 换纸批样例：放行、共同偏移暂扣、无同区基准暂扣、缺批号转人工，并附补扫记录 |
| `GET /api/proofswatch/overview` | 默认额度和样例处置 |
| `POST /api/proofswatch/run` | 用 `capacity` 和 `strategy` 调整派单，也可同时提供 `records`、`as_of` 与 `rescans` |
| `GET /api/proofswatch/stages/<环节>` | 样例的分环节核对，可传相同额度、策略 |

导入 JSON 对象时 `records` 为 1–2500 条单据，`as_of` 为整数工日；默认第 96 日。额度接受 1–60，策略接受 `balanced` 或 `focus`。入站异常保留于第一环节。整批缺少成熟窗口时响应 422 并给出原因。

换纸票在单据上以 `paper_change: true` 加 `paper_batch` 标记；缺纸批号的换纸票在入站隔离转人工，不占工位。补扫通过可选的 `rescans` 数组提交（`{paper_batch, zone, field, after}`，1–500 条，`field` 为六个量测字段名），需与单据一并提交。放行结论在响应 `paper_release.verdicts`、纸批共同偏移在 `paper_release.batches`、工位账在 `paper_release.ledger`，页面第 9 环节「换纸放行」可查这三项及转人工隔离行。

```sh
docker compose exec -T app python -m proofswatch.entry evaluate --input sample_data/print_tickets_sample.json --capacity 9
docker compose exec -T app python -m proofswatch.entry evaluate --input sample_data/paper_change_sample.json
```

在网页筛选单号、作业区或原因，点击结果中的单号查看完整字段与处置证据。下载 JSON 可检视结果、对照原始资料摘要和模型特征版本。
