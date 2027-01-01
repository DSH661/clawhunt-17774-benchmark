# Token 估算（tokens）

方法：**char/4 粗估**（已明确标注为估算，未使用外部 tokenizer）。

| 范围 | 字符数 | 估算 token |
|---|---:|---:|
| task docs (TASK/BASELINE/DIAGNOSIS/repro) | 20201 | 5050 |
| initial workspace (code + tests + scripts) | 55710 | 13928 |
| reference solution (code + migrations + commands + docs) | 72787 | 18197 |
| verifier (run_verifier + oracle + goldens + variants + reports) | 118852 | 29713 |
| docs/rubric/milestones/trial/audit/records | 496445 | 124111 |
| logs raw outputs | 0 | 0 |
| **合计** | **763995** | **190999** |
