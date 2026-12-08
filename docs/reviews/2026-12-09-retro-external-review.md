# 复盘:外部评审为什么找到了我们漏掉的问题(2026-12-09)

参与者:所有者 + windows-opencode。外部评审:Gemini 第一轮(对 `7dd2135`,8 条硬伤 + 6 条规格问题,全部属实,修复落在 `0ddf2ff`)。Gemini 第二轮已安排(对 `e160b1a`,已推送;接收模板见本文末节)。
范围:watch/handoff 功能从落地到 `0ddf2ff` 修复的完整评审周期,以及它对 horizontal-review skill(`~/.agents/skills/horizontal-review/SKILL.md`)的后续优化输入。
先例:同一方法论的第一次闭环在 workspace/task-manager(docs/reviews/2026-11-30-retro-external-review.md),本文档复用其结构。

## 事件线

| 时点 | 事件 | 结果 |
|---|---|---|
| 2026-11-30 | 内部评审 #1:横向审计(external-review lens,`eda7fad`) | 6 条:PROTOCOL 带盘符、`_portable` 双实现漂移、remove 无 ownership、假 `removed: true`、装后不 hash 比对、无登记簿 → INVARIANTS.md 诞生 |
| 2026-12-08 | 内部评审 #2:watch 横向审计(未提交改动) | 4 条:快照非 join、replay 在中断守卫外、reply rc=1 兄弟位是 4、`_list`/`_call_mempalace` 重复 |
| 2026-12-08 | 内部评审 #3:自审 + palace 活探针 | 2 条自身错误假设:limit 500 "上限"(实为 clamp)、`acks_since` 该用 `--since-created-at` |
| 2026-12-08 | 内部评审 #4:grok 真实跨 harness 轮(只读 31 分钟) | 3 条全证实:remove 先删 marker 再查分支、`project_slug` 空串 vs `project` 回退、未创建路径大小写敏感 → 修入 `7dd2135` |
| `7dd2135` | 仓库公开;Gemini 第一轮 | **8 硬伤 + 6 规格全部属实** → `0ddf2ff` 修复;每个前提先对仓库源码 + palace 源码 + 活 CLI 核实;10 例变异 harness 证明每钉无修复即红 |
| `e160b1a` | selftest --live(P10) | 闭环"fake 无法证明 palace 契约"类;首跑即抓出 `live` 局部变量遮蔽 CLI 旗标(红钉) |
| 2026-12-09 | 推送 `e160b1a`;Gemini 第二轮进行中 | 本文档 = 第一轮复盘 + 第二轮接收模板 |

决定:第一轮复盘即日完成。第二轮审核内容到达后填 §Round 2;SKILL.md 的编辑**必须**批处理并在新会话执行(前缀缓存纪律:SKILL.md 编辑使每个会话约 11k 缓存 token 失效,禁止会话中途改),本会话只产出本文档。

## 核心问题:四轮内部评审 + 全绿 selftest 之后,Gemini 为什么还能找到 14 条

把 14 条按模式归类,答案和 task-manager 那次同构,但类别不同——task-manager 七条全是跨切面一致性漂移;本轮 14 条里 nth-site 类只有 2 条,大头是**我们当时根本没有的维度**:

| 模式 | 实例 | 我们当时的机制为什么看不见 |
|---|---|---|
| 失败路径从未枚举 | H1, S3, S4 | selftest 的 fake 永远成功(库总能打开、源文件总在);审计读"承诺路径是否实现",不问"每一步失败时发生什么" |
| fake 镜像假设 | H2, S6 | 绿色测试证明代码符合我们对 palace 的想象,不证明 palace 契约;reader fake 永远吐合法 JSON,所以死锁不可见 |
| 并发与生命周期 interleaving | H3, H4 | 单线程逐行读 + 一次一个 child 的 selftest;三个线程写一个文件不是读出来的,是问出来的 |
| 第 N 处落点 / 平行路径忘抄 | S1, S6 | 11-30 给 remove 加了 ownership,add 漏;send 用了 `--goal-file`,reply 没抄 `--body-file`。task-manager F12/F3 同类——教训当时还活在散文里 |
| 类型与平台语义 | H5, H6, H7, H8 | 保留设备名、`.cmd` shim、8191 命令行、bool-is-int、字符串比时间戳:各自都撞过,从未作为整体维度枚举 |
| 承诺执行时点 | S5 | 我们 12-08 刚给 palace 契约定义了"快照不是 join",却没有把同一个问题问到自己的 `up` 日志行——意图填充 |

## 逐条追溯(14 条 × 为什么没看到 × 现在的落点)

编号 H1–H8(硬伤)/ S1–S6(规格),内容与 `0ddf2ff` 提交信息一致。

| # | 发现(file:symbol) | 我方哪轮本应看到 | 为什么没看到 | 现在的落点 |
|---|---|---|---|---|
| H1 | `bin/agent-lease.py` `_connect` 在 try 外;db 打不开 → traceback 而非 exit 4 | selftest + INV#5(承诺 rc 4) | 失败路径未枚举;INV#5 的钉没覆盖"库打不开"这半边承诺 | INV#5 钉扩为 unopenable db = rc 4;skill Axis C "failure exit" |
| H2 | `bin/agent-handoff.py` `_read_stdout` 非对象 JSON 行 → 守护线程 raise → 主循环 `events.get()` 死锁 | #2 审计看过 reader;selftest fake 流永远合法 | fake 镜像假设;畸形输入不在任何轴上 | INV#9(bad_json + finally 哨兵);skill hazard 行 1 |
| H3 | watch.log 三线程并发写;child 先注册后记启动行;shutdown 逐级升级 | #2 审计(单线程读) | interleaving 没有生成器 | INV#9;skill hazard 行 2/3 仅弱覆盖(见 G2) |
| H4 | pending/skip 原子写(mkstemp + os.replace);`<agent>.pending.json` 命名;legacy 迁移 | 12-07 lesson 写了 pending 持久化,但没问崩溃窗口 | 崩溃安全未枚举;legacy 名字当时只有实机证据 | INV#9;skill hazard 行 3(atomic writes) |
| H5 | `_load_config` bool 当 int;空 suffix/命令拒绝;最长优先;模板单遍渲染 | #2 审计查过 config 合并逻辑 | 配置值域校验没有生成器 | INV#9 部分;skill 仅 bool-is-int 一行(见 G6) |
| H6 | inbox 时间戳按 datetime 比;空 inbox 停止 ack 分页 | 12-02 UTF-8 lesson 后改过 inbox | 类型语义(字符串 vs datetime)没人问 | INV#8/#9;skill hazard 行 4 |
| H7 | `_parse_json` 前导容忍;`safe_name` 保留名+长度;`_command` 走 shim;install-check rc 4 | #3 探针验过 `--json` 形状 | 平台面不是整体维度 | INV#5/#9;skill hazard 行 1/2/3 |
| H8 | `bin/fleet_common.py` `_portable(home)` 为 `"~"` 而非 `"~/."` | INV#1 钉走 temp 路径 | 归一化边界值没进钉 | `0ddf2ff` 修复;INV#1 |
| S1 | `bin/agent-worktree.py` `add`:外来代理经 owner marker 劫持 kept unmerged 分支 | #1 审计——给 remove 加 ownership 的同一轮 | nth-site 漂移:guard 落在 remove,add 漏;"grep 兄弟"教训还是散文 | INV#4 现在两工具双向;skill Axis A |
| S2 | `add` 先清 stale worktree 注册 | 同上 | 同上 | INV#4/#6 |
| S3 | `remove` 缺 topic 返回 0 absent 而非 no_owner_marker | INV#5/#7 | 失败路径诚实性 | INV#7 钉 |
| S4 | detached-HEAD 诚实报告;`--force` 下 branch -D 失败 → rc 4 | INV#5/#7 | 同上 | INV#5/#7 钉 |
| S5 | watch 的 `up` 只在身份锁 + pending 载入后记 | #2 审计刚定义"快照不是 join";PROTOCOL 定义 done = up | 意图填充:join 问题问到了 palace 契约,没问到自己的日志行 | INV#9;skill Axis C(时点仍弱,见 G7) |
| S6 | `cmd_reply` live body 走 `--body-file` | 12-02 lesson 已知 8191 限制;send 已用 `--goal-file` | 平行路径忘抄兄弟路径(task-manager F3 同类) | INV#8/#9;selftest --live(`e160b1a`)端到端钉 |

## 根因排序

1. **生成器语料自指。** 四轮里三轮是同一作者心智模型的重复遍历,生成器集合 = 我们自己过去踩过的坑。grok(不同语料)找到 3 条,Gemini(又一种语料)找到 14 条,而作者重复轮的边际收益在 #2 之后趋零。**重复不是覆盖;覆盖靠换读者或换生成器。**(palace 抽屉已录为方法论 v2 第 3 条)
2. **意图填充。** 作者读的是"代码想做什么";意图形状的缺口对意图形状的阅读不可见。S5 最典型:刚定义完 join,自己的 `up` 行同病未查。
3. **fake 镜像假设。** selftest 的绿 = 代码符合我们的假设 ≠ 符合系统(H2、S6)。这是 P10 的根源,`e160b1a` 的 selftest --live 才在仓库层闭环;skill 层落了"契约从真实系统推导,不从 fake 推导"一行。
4. **conformance 检查没有 enumeration 对偶。** 我们所有门都在问"承诺路径是否被实现",没有任何一个问"每一步失败时、每个并发参与者、每个平台边界上会发生什么"。Gemini 的清单本质上是这三问的产物。

一个必要的诚实修正:grok 也是新鲜读者,也没找到这 14 条——**新鲜度不是充分条件,语料才是主导**。fresh-context 重审的价值在于换了语料,不只是换了眼睛。

## 已落地的对策(从本轮到落点)

| 对策 | 落点 | 锚定的 miss |
|---|---|---|
| hazard 参考 6 行(解析/子进程/文件名/时间戳/资源/平台) | skill "Axis D hazard reference" | H2/H3/H4/H6/H7 及此前 task-manager、ai-app-designer 轮 |
| "契约从真实系统推导,不从 fake" | skill 末行 + selftest --live(`e160b1a`) | H2、S6 |
| INV#4 双向 ownership、INV#5 失败路径 rc、INV#9 watch 机制 | INVARIANTS.md + 各 selftest 钉 | H1、S1–S4、H2–H5 |
| 外部评审先产我方候选台账再读清单 | skill 步骤 4 | task-manager 对策 3 的转移 |
| 修复前核实外部补丁每个前提 | LESSONS 2026-12-08 + 本文 §Round 2 流程 | 本轮 apply 前的核实流程 |

## 残余缺口(第二轮的假设,G1–G7)

第二轮 Gemini 的价值 = 检验这七个缺口哪些是真窟窿:

- **G1 外部系统源码阅读没有强制步骤。** skill 说了"从真实系统推导",但没有步骤说"凡行为主张命名外部工具(限制、参数、回退),先读它的源码/`--help`"。grok 轮的教训:探针显示行为,源码显示规则。
- **G2 并发参与者枚举没有独立生成器。** "三线程写一个文件"需要专门一问:每个共享资源,列出全部并发读写者。目前只藏在文件名 hazard 行的一个短语里。
- **G3 fresh-context 重审触发面过窄。** skill 只对 "major feature in author mode" 触发;本轮 14 条全部在作者模式的普通 feature 上漏掉。但注意上面的诚实修正:触发重审的理由应该是"换语料",不只是"换眼睛"。
- **G4 hazard 表是枚举不是推导。** 表自己承认 "a generator, not a claim of exhaustive coverage"。表外类必漏;校准只能靠持续的外部轮 + seeded-bug fixture。
- **G5 钉的覆盖面不可查。** Axis B 查钉**存在**,不查钉覆盖了承诺的**失败半边**(INV#5 有钉但没钉"库打不开"就是实例)。
- **G6 配置值域校验类缺行。** 空串、类型、顺序(最长优先)、单遍渲染——只有 bool-is-int 一行。
- **G7 承诺执行时点缺行。** "up 在条件成立前记" = 快照非 join 的自家变体,hazard 表没有对应问题。

## Round 2 接收流程(对 `e160b1a`,Gemini 结果到达时执行)

1. **先独立后对照**:先按 skill 步骤 1–3 对 `0ddf2ff..e160b1a`(或整个 `bin/`)跑一轮我方 horizontal pass,产出候选台账,再读 Gemini 清单(skill 步骤 4 的纪律)。
2. **逐条三分类**:(a) 生成器已有但未执行 = 执行缺口;(b) 生成器缺失 = generator gap;(c) 文档化意图/误报 = 裁决并给出证据。
3. **(b) 类才进 skill**:按维护节规程——命名生成器("在每类 Y 的每个 X 处问 Z"),带证据锚定,小型 seeded-bug fixture 验证 fresh-context reviewer 能产出该候选。
4. **apply 前核实每个前提**(仓库源码 + palace 源码 + 活 CLI)——第一轮的既定流程。
5. **SKILL.md 编辑批处理、新会话执行**(前缀缓存纪律);本会话不碰 skill 文件。
6. **闭环**:本文档 §Round 2 表 + LESSONS 追加 + palace 抽屉。

填写模板:

| # | Gemini 发现 | 我方机制本应看到 | 为什么没看到 | 分类 a/b/c | skill 落点(行/轴/新) |
|---|---|---|---|---|---|
| | | | | | |

## 复现检查

- hazard 表每行能指出锚定的真实 miss(来源仓库 + 轮次);指不出的行是未锚定项,补锚或删。
- 每个新生成器有 seeded-bug fixture,且 fresh-context reviewer 用当前 skill 能产出该候选。
- `selftest --live` 绿;INVARIANTS 各钉绿;`git grep '[A-Z]:\\'` 干净。
- 本文档 §Round 2 表填满,每行有分类;`(a)` 类缺口另有流程修正(执行),`(b)` 类进了 skill(生成器)。

## 落点索引

- 本仓:本文档、LESSONS.md 2026-12-08/12-09 各条、INVARIANTS.md #4/#5/#8/#9、提交 `0ddf2ff` / `e160b1a`
- 全局:`~/.agents/skills/horizontal-review/SKILL.md`(v2:6 阶段 + Axes A–D)、`~/.config/opencode/lessons/2026-11-30-review-traversal-diversity.md`
- 先例:workspace/task-manager/docs/reviews/2026-11-30-retro-external-review.md
- palace:wing `opencode`/room `lessons`(方法论 v2、遍历多样性)、wing `agent_fleet`/room `coordination`(各轮记录)
