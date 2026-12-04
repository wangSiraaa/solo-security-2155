# 复核证据产物

这些文件由确定性场景和 Git 工作树命令生成，固定时钟为
`2026-12-04T10:00:00+08:00`（alternate profile 的时隙为 14:00–15:00，但业务时钟
仍使用同一固定戳；时间线中的分钟数是相对各自时隙起点）。

| 文件 | 来源 | 说明 |
|------|------|------|
| `initial-commit-parallel-probe.json` | `.worktrees/initial` @ `2fa8cb9` + `scripts/probe_initial_parallel.py` | 初始内核中旧牌 `T-0001` 可验证、同页新张 `NEW-SIGN-P1` 为 `in_printer` |
| `initial-worktree-tests.log` | 初始提交工作树 `python3 -m unittest discover -s tests` | 原 23 个测试全部通过 |
| `test-suite.log` | 交付分支主工作树 | 新增 sign-line 后共 36 个测试全部通过 |
| `canonical-review.json` | `python3 -m secureprint.signline review --format json` | 完整端到端结构化报告 |
| `canonical-review.txt` | 同上 `--format text` | 复核人可读报告 |
| `install-worktree-tests.log` | `.worktrees/install-run` @ `cc17a48` | 装架实现提交上的全部 36 个测试 |
| `install-worktree-old-page-regression.log` | 同一工作树 `tests.test_release` | 旧页/取件回归 23 个测试 |
| `alternate-install-worktree-run.json` | 同一工作树 `replay --profile alternate --strategy spare_no_stop --format json` | 换方向/架号后的新单结果 |
| `alternate-install-worktree.txt` | 同上 `--format text` | 可读换组结果与架位时刻 |
| `git-worktree-verification.txt` | `git worktree list` 与两个工作树 HEAD/status | 工作树和交付分支留痕 |

复现命令见 `../README.md` 的“临时展线方向牌换线”和
`../docs/方向牌换线执行报告.md`。
