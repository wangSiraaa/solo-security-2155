# 保密文印室发件服务（模拟）

> 保密文件只印出了正面，谁可以从取件格里拿走这一张纸？

**答案：谁都不行。** 只要有一面（例如背面）尚未回报，或回报后仍无法唯一
归到某一个人，这张纸就仍可能带他人的保密内容。它必须留在格子里（或放进
隔离袋），由柜员核实后安全清退，**不能签给当前取件人**。本服务把这条规则
落成代码：发件签认只认“按每张在途实纸还原出的当前状态”，绝不按工单上写的
归属来放行。

## 为什么这样设计

题目强调三件事是**不同事件**：

1. 设备接令（`submit_job`）；
2. 纸张经过正反两面（`report_face(FRONT/BACK)`）；
3. 纸张落入逐格独立上锁的取件箱（`report_receipt(CELL)`）。

所以所有权**不能**从工单推断，而必须对每张实纸用
**流水号 + 两面标记 + 传感器回执**重新还原。残留工单可能在换人后才传来
“背面完成”的回报，因此：
- 面标记与回执都是**追加式**，最新一条胜出；
- 面标记自带 `job_id`，可以来自旧工单（`OLD-JOB`），与当前作业无关；
- 任何一张在途纸变化，都会让**在此之前签好的领条失效**（`_sweep_stale_slips`）。

## 还原规则（`Sheet.face_reconstruction`）

每面按最新面标记给出三种状态：

| 状态 | 含义 | 可否放行 |
|------|------|----------|
| `unknown` | 该面尚无任何标记 | 否（可能带任何人内容） |
| `ambiguous` | 候选归属 ≥ 2（如 `{甲,乙}`） | 否 |
| `confirmed` | 候选归属唯一 | 仅当两面都唯一且同属收件人 |

判定顺序（`_check_sheet_for_release`）：
1. 任一面**只可能**属于别人 → `ForeignContent`；
2. 任一面未知、或可能是收件人也可能是别人 → `AmbiguousOwnership`（“仅背面
   可能带他人内容也不能交”的情形）；
3. 内容确认后，还要求最新回执是**已上锁的箱格**（`IN_CELL`），否则
   `UnsafeLocation`；
4. 该格若已被签给别人，`SameCellConflict`。

## 回执与事故

- `CELL`：落入上锁格 → `in_cell`，可参与签认。
- `JAM` / `TRAY`（卡纸、敞口废纸盘）：**不**登记为安全送达，而是
  `quarantined` 并写审计事件 `incident.quarantine`；可由柜员核实后
  `dispose_quarantined` 安全清退。
- 卡纸可 `clamp_clear_and_reprint`：旧纸作废，**重新生成一张新实纸**（新的
  流水号），并把已知面标记带过去。

## 齐套签认

- 收件人须先签**保管承诺**（`sign_commitment`）。
- `sign_claim` 只有在整份材料（作业全部页的活跃实纸）都还原为“确属本人且都在
  上锁格内”时才成功；否则 `NotComplete` / 各类拒绝。
- 领条（`ClaimSlip`）会**预占箱格**（`signed_to`），但**签领条 ≠ 交纸**。
  必须本人在场才 `deliver`（`present=True`）；否则 `RecipientAbsent`。
- 全局不变量：**同一张纸永远不能出现在两条送达记录里**；同一格不能同时被两条
  有效未交领条占用。纸交出去后格子清空、可再次使用；历史留在台账里。

## “仅剩一个空安全格、甲乙两人”的排印策略

见 `secureprint/planner.py`、`secureprint/scenarios.py`。

建模：
- **一个**空格（`FREE`），但纸一交出去格子就空出来 → 规划的是**先后顺序**；
  一次只放一张“已查明纸面的新纸”（`place_confirmed_sheet`）。
- 甲：两张都须本人收取，第一张已在甲自己的格（`JIA`），第二张未印；甲
  **收齐才同时领走**（`must_collect_all`）。
- 乙：一张密件，要求立即取，乙马上到（到达早、停留窗口短）。
- 设备可替**尚未到场**的人“先补印”（这正是“先补甲”的含义）；但**交纸**
  必须本人在场。

规划器从**同一初始状态**分别模拟两种顺序，并如实给出各自的下行情景：

| 顺序 | 结果 | 风险 |
|------|------|------|
| 先补甲 | 甲的成套单保住，甲到场后同时领走、腾出两格 | **若甲晚于乙的窗口，乙可能空手**，须等甲到场腾格后再补乙 |
| 先办乙 | 乙立刻取走一份请求，格子立刻空出 | **若乙临时改期，乙的单据占着最后一格，甲的附件仍不能交齐** |

两次“临时到场变化”会**翻转建议**（可在 `run_two_arrival_changes` 输出中看到）：

- **甲晚到、乙按期** → 建议 `乙→甲`（若先补甲，乙空手）。
- **乙改期、甲按期** → 建议 `甲→乙`（若先办乙，甲不能齐套）。

不论选哪种顺序，底层 `ReleaseService` 都保证**同一张纸、同一箱格不会签给
两个人**。

## 运行

```bash
python3 -m unittest discover -s tests -v   # 全部测试
python3 -m secureprint.demo                # 两个场景的可读演示
```

仅用标准库（`sqlite3` 持久化、`unittest` 测试）。

## 模块

| 文件 | 职责 |
|------|------|
| `secureprint/models.py` | 实纸、面标记、回执、箱格、工单、领条、台账、审计 |
| `secureprint/service.py` | 还原、签认、交付、失效、隔离、持久化 |
| `secureprint/planner.py` | 一个空格下的先后顺序模拟与建议 |
| `secureprint/scenarios.py` | 构造题述初始状态；两次到场变化 |
| `secureprint/store.py` | sqlite 原子快照（重启后按件号可查） |
| `secureprint/demo.py` | 可读演示 |
| `tests/test_release.py` | 端到端测试 |

## 重启后按件号查“谁实际收到了什么”

`who_received(ticket_id)` 从**台账**（持久化）读取：只有真正交出去的领条才会
出现在台账里，返回收件人、实纸流水号、箱格号与时间。被隔离/未交付的领条
`delivered=False`，不会被伪记成送达。

```python
svc = ReleaseService.reopen(CustodyStore("custody.db"))
svc.who_received("T-0001")
# {'ticket_id': 'T-0001', 'recipient': '甲', 'sheets': [...], 'delivered': True, ...}
```

## 临时展线方向牌换线（`secureprint.signline`）

在同一套“实纸 / 工单 / 取件号 / 传感器回执”内核上，新增了展馆方向牌的替补认可、
交接回单、支架时隙排程、装架和来客查牌闭环。核心边界仍然是：

- 同工单同页的新物理张可以只是打印机口的备印；`Job.active_serial` 会把它作为
  页查询的最新活动纸张返回，但**旧取件号仍只验证旧实纸**。
- 没有馆方有效替补认可时，保留已批准旧牌和旧取件约；旧牌无意替换时仍可凭旧
  取件号领走。
- 即使已有批准、新纸已核验并出现在交接箱，也必须凭同一张交接回单完成装架，并经
  来客查牌入口确认后，访客方向才切到新版；已启动导览的实际指向单独留观察记录。
- 回单支持恢复后换支架；尺寸被现用支架拒收时生成 `pending_rack` 待装记录，不
  静默换架、不作废回单。
- 两个地点共用一个时隙：入口不能停读，侧廊允许停一个时隙；只有一套备用架，占用
  后保留到时隙结束。`stop_reuse_original` 方案只完成允许停读的侧廊；
  `spare_no_stop` 方案只完成使用备用架的入口。

### 复核人本地入口

```bash
# 完整确定性故事：初始并行、批准换线、撤认可保旧、尺寸待装、两处排程、换组重跑
python3 -m secureprint.signline review

# 机器可读完整报告
python3 -m secureprint.signline review --format json --output artifacts/canonical-review.json

# 只看初始提交中“旧牌取件 + 同页新张仍在打印”的并行状态
python3 -m secureprint.signline baseline

# 印牌台回单 trace：原纸、候用纸、此刻有效版、装架单和时间线
python3 -m secureprint.signline trace

# 在另一个 Git 工作树中换一组方向和架号重跑
python3 -m secureprint.signline replay \
  --profile alternate --strategy spare_no_stop --format text

# 或使用仓库根目录的可执行入口
./bin/signline-review --format text
```

新增测试：

```bash
python3 -m unittest discover -s tests -v
```

关键确定性结果（固定时钟）：

| 问题 | 结果 |
|------|------|
| 妥当入格旧牌的取件号 | `T-0001` |
| 旧取件号此刻能否验证 | `True`（验证对象是 `OLD-SIGN-P1`） |
| 页查询给出的活动纸张 | `NEW-SIGN-P1`，状态 `in_printer` |
| 无馆方批准时的统一决定 | `KEEP_OLD_SIGN_AND_OLD_PICKUP` |
| 已批准空架换线后来客入口 | `OLD-A/西展厅` → `NEW-A/V2-东向核准稿/东展厅`，架 `RACK-EMPTY-A` |
| 撤回新牌工单的认可后重复同一申请 | `INS-... status=kept_old`，入口仍为 `OLD-C/西展厅`，旧票仍有效 |
| 恢复同一回单并换 A1 专用架装 A2 牌 | `INS-... status=pending_rack`，回单保留，入口仍为旧牌 |
| canonical 停读复用方案实际换成 | `SIDE_CORRIDOR`（`SIDE-OLD-V1/西` → `SIDE-NEW-V2/北`，t=20 撤旧、t=25 装新） |
| canonical 备用架方案实际换成 | `ENTRY`（新牌上 `RACK-SPARE-01`，t=10 占用并保留到 t=60） |
| alternate 换组方案实际换成 | `NORTH_GATE`：`NG-OLD-A3/南中庭` → `NG-NEW-B4/西展厅`，架 `RACK-SPARE-B7` |

### Git 工作树与交付分支

```bash
# 初始提交单独检出，复查原来的取件/备印并行实现
git worktree add --detach .worktrees/initial 2fa8cb956bdc35c753b2b1b5f3ba5e3228ca6863
cd .worktrees/initial
python3 -m unittest discover -s tests
cd /workspace
PYTHONPATH=/workspace/.worktrees/initial \
  python3 /workspace/scripts/probe_initial_parallel.py \
  > artifacts/initial-commit-parallel-probe.json

# 本机交付分支（本环境最终分支名即为 delivery）
git checkout -b delivery

# 装架实现提交后，另检一个工作树再跑换组场景
git worktree add --detach .worktrees/install-run cc17a487cbeb3eab13d2588175663f77e951a3ba
cd .worktrees/install-run
python3 -m unittest discover -s tests
python3 -m secureprint.signline replay \
  --profile alternate --strategy spare_no_stop
```

`.worktrees/` 已加入 `.gitignore`，不会把链接工作树误提交到交付分支。

