# 配置与命令

供执行 skill 的 Agent 按需读取：配置字段或采集结果不明确、需要回查证据时使用。

## 环境处理

安装、首次运行或遇到解释器或依赖错误时，确认 Python 3.10+、Git 和配置时区可用。选择当前宿主已有的解释器，例如 Windows 的 `python`、`py -3` 或 POSIX 环境的 `python3`，不要固定使用某个系统路径。以下命令中的 `python3` 仅作示例。

优先使用当前打开工作区绑定的 Python，但先确认它能在当前终端执行、满足版本要求并访问会话数据和输出目录。Windows 与 WSL 属于不同运行环境，不混用两侧的解释器和路径；没有合适的工作区解释器时，使用当前宿主可用的 Python。

首次安装或环境报错时，运行同目录的 `verify_env.py --timezone <实际配置时区>`。默认检查 `Asia/Shanghai`，输出 JSON 包含 Python 版本、Git、SQLite、时区和平台信息；退出码 0 表示依赖就绪，1 表示有缺项，按 `errors` 定位。脚本只读检查，不安装依赖。正常生成无需每次重复检查。

缺少依赖时由 Agent 在用户已授权的安装范围内处理，遇到实际权限限制使用宿主的授权流程，不要求用户编辑脚本或手动试命令。时区名称正确而系统缺少数据时，用同一解释器安装 `tzdata` 后复查；无法完成时说明具体原因，不改用错误时区。正常使用不重复安装、不覆盖已有个人配置，采集脚本自身不联网安装依赖。

## 命令

以下命令中的脚本路径应替换为 skill 所在目录的绝对路径，解释器使用当前环境已检查可用的 Python。

```bash
python3 scripts/daily_report.py collect --date 2026-10-20
python3 scripts/daily_report.py save --evidence <collect返回的evidence_file> --candidate <本次候选文件>
```

`collect` 的 `--print` 只打印证据、不写文件；`--exclude-session ID` 可重复使用。默认按 `style` 选择篇幅，`--mode detailed` 临时覆盖。保存自动沿用采集记录的篇幅与证据目录；`--replace` 用于明确覆盖已有日报。

以采集结果中的实际 `evidence_file`、`report_file`、`report_mode` 为准，不根据命令示例拼接文件路径。缺省时区为 `Asia/Shanghai`，输出目录为 `~/daily-work-reports/`；解释“今天”“昨天”时按实际配置计算。

两命令均支持 `--output-dir` 和 `--config`。采集时目录优先级：命令行 > 配置 > `~/daily-work-reports/`；保存时默认找到证据路径中的 `_raw` 并使用其父目录，显式参数可覆盖。

输出路径不可写时，按报错中的路径定位问题，使用 `--output-dir "<可写目录>"` 重试。

用 `python3 scripts/daily_report.py config` 查看设置；持久修改使用 `config --set '{"style":"detailed"}'`，只更新指定字段并保留其他配置。修改对象映射时先读取并合并已有项；无效配置不会覆盖原文件。临时覆盖不会修改配置。

## 补充采集

自动采集无资料，或用户明确使用的工具未被采集时，由当前 Agent 根据本机已安装工具、当前工作区和工具的数据目录定位会话记录。先检查路径和少量样本，确定格式后只读提取目标日期的用户消息与助手文字；不遍历整台电脑，不读取凭证或登录文件，不按文件修改时间推断消息日期。已有来源正常时，只补缺失部分。找不到记录或不能核对日期时说明缺失范围；仅在工具或数据位置无法判断时询问用户。

发现现有解析器支持的数据目录时，用包含原有设置的临时配置指定 `sources` 后重新运行 `collect`；只有用户要求长期保存时才修改个人配置。格式不兼容时，将核对过的原文片段写入本次创建的临时 JSON 数组，再运行：

```bash
python3 scripts/daily_report.py collect --date YYYY-MM-DD --supplement <补充消息.json>
```

每条记录包含 `source`（实际工具名）、`session_id`、`timestamp`（带时区的 ISO 时间）、`role`（`user` 或 `assistant`）、`text`（原文片段）、`cwd`（原记录中的工作目录，未知填 `null`）、`source_file`（可回查的本机原文件绝对路径），以及 `source_line`（从 1 开始的行号）或 `source_key`（数据库键或 JSON 定位）。跳过系统注入、压缩摘要、思考过程和完整工具输出；不得补造时间、目录或完成结论。

脚本对补充消息执行日期筛选、目录过滤、会话排除、脱敏及去重，和自动资料一起归档；后续沿用 `save` 的覆盖保护。正文有新增补充材料时应生成更新稿，即使原有自动采集结果为 `up_to_date`。成功保存后清理本次补充文件及临时配置，保留原始记录和归档证据。

## 配置

默认读取 `~/.config/daily-work-report/config.json`，也可用 `DAILY_WORK_REPORT_CONFIG` 或 `--config` 指定。仅需填写要修改的项，字段见下表。路径支持 `~`、环境变量，相对路径按运行目录解析。

最小配置示例，可直接作为 `config --set` 的 JSON 变更：

```json
{
  "output_dir": "~/daily-work-reports",
  "style": "brief",
  "repositories": ["~/work/orders"]
}
```

`~` 始终表示执行 Python 的当前用户主目录。Windows 原生 Python、WSL 内 Python 各有自己的主目录与配置；同一台电脑中也不会自动共用。

| 字段 | 默认与作用 |
| --- | --- |
| `output_dir` | `~/daily-work-reports`，固定保存证据、正文和生成状态 |
| `style` | `brief`，可设为 `detailed` |
| `timezone` | `Asia/Shanghai`，按本地午夜至次日午夜筛选，支持夏令时 |
| `sources` | `{}`，工具名到目录列表的映射；各工具未配置或列表为空时自动发现 |
| `project_roots` | `[]`，额外扫描这些目录下没有会话的 Git 仓库 |
| `repositories` | `[]`，明确列出的仓库路径，直接读取，不递归扫描 |
| `include_dirs` / `exclude_dirs` | `[]`，纳入或排除目录及其后代，排除优先 |
| `exclude_session_ids` | `[]`，忽略指定会话 |
| `project_names` | `{}`，绝对目录路径到展示名的映射 |
| `author_emails` | `[]`，默认读取各仓库生效的邮箱；配置后精确匹配这些邮箱 |
| `redact_patterns` | `[]`，追加 Python 正则脱敏规则 |
| `max_text_chars` / `scan_depth` | `3000` / `4`，单条消息长度和额外仓库扫描深度 |

`repositories` 与 `project_roots`、会话关联仓库和当前工作区合并去重，不作为独占白名单；纳入和排除目录规则对所有来源生效。清单中的路径不可访问或不是 Git 仓库时，采集结果会说明该项未能读取，其他仓库继续采集。

Git 提交涉及任一排除路径时，保守跳过整条提交，避免提交标题带出排除内容。工作区状态逐条过滤，重命名的任一路径被排除时整条过滤；存在范围过滤时不输出整仓 diff 统计。

### 会话数据目录

统一使用 `sources.<工具名>` 配置目录列表：

| 配置项 | 目录内容 | 自动发现 |
| --- | --- | --- |
| `sources.codex` | 含 `sessions/` 或 `archived_sessions/` 的数据根目录 | `CODEX_HOME` 或 `~/.codex` |
| `sources.claude` | 含 `projects/` 或 `history.jsonl` 的数据根目录 | `~/.claude` |
| `sources.cursor` | 含 `workspaceStorage/`、`globalStorage/` 的 User 目录 | 当前系统的应用数据目录 |
| `sources.qoder` | 含 `projects/` 的 Qoder 数据根目录；可配置多个根目录 | `~/.qoder`、`~/.qoder-cn`、`~/.qoderwork`、`~/.qoderworkcn` |
| `sources.agy` | 含 `conversations/` 或 `history.jsonl` 的 Antigravity CLI 数据根目录 | `~/.gemini/antigravity-cli` |

每项均可包含多个路径，显式路径替代该工具的自动发现。修改 `sources` 中某个工具时，会保留其他工具的配置。

Qoder CLI 的会话通常位于 `~/.qoder/projects/`，Qoder CN 使用 `~/.qoder-cn/projects/`。旧版 Qoder IDE 可能位于同一根目录的 `cache/projects/*/conversation-history/`，旧版 CLI 还可能只有 `logs/sessions/`。QoderWork 或部分 IDE/桌面版本使用独立的 `~/.qoderwork/projects/`（CN 版本可能是 `~/.qoderworkcn/projects/`）。这些 JSONL 会话采用相近的记录格式，工具会统一读取并标记为 `qoder` 来源；产品之间的历史不会自动互相同步。若某个客户端只把历史保存在自己的应用数据库中，自动发现不会猜测或读取该数据库，可将实际的 `projects` 数据根目录写入 `sources.qoder`。

### Cursor 数据位置

自动发现使用当前平台的系统目录，不依赖固定用户名：

| 运行环境 | 默认 User 数据目录 |
| --- | --- |
| Windows 原生 | `%APPDATA%/Cursor/User` |
| macOS | `~/Library/Application Support/Cursor/User` |
| Linux | `~/.config/Cursor/User`，设置了 `XDG_CONFIG_HOME` 时沿用该目录 |
| WSL | 先发现 Linux 侧目录，再尝试当前用户对应的 Windows 目录 |

以上是系统默认位置；使用自定义数据目录、不同 Windows/WSL 用户名或自定义挂载位置时，将 Python 实际可访问的 User 目录填入 `sources.cursor`。Windows 配置中的路径可使用正斜杠，或按 JSON 规则转义反斜杠。

Windows 盘符路径只在 WSL 中转换成其默认挂载路径，不在原生 Linux 或 macOS 中转换。远程工作区、非默认 WSL 挂载等情形可能无法自动核对 Git，不会据此猜测仓库。

## 证据与保存

`_raw/YYYY-MM-DD/<版本摘要>.json` 包含按项目归组的会话、提交及当前工作区快照。版本摘要基于整份素材（含快照和篇幅），排除仅采集时间的变化；它与判断日期素材变化的 `evidence_digest` 用途不同。新素材另存版本，相同版本复用，不覆盖已有文件。消息保留 `id`、`source_file` 和截断标记，使用 `source_line` 或 `source_key` 回查原文。日期按消息时间和 Git committer timestamp 筛选；没有作者邮箱时跳过提交并告警。`git_only` 是无会话的提交项目，`unattached_sessions` 是无法归属的会话。

证据中的 `sources` 表示各工具的数据目录是否发现，与个人配置中用于指定目录的 `sources` 结构不同；不要把采集状态回写到配置。

证据归档、`collect --print` 和 `save` 写出的正文会将识别到的裸 JWT 和带 `Bearer` 前缀的 JWT 替换为 `[REDACTED]`。

`evidence_digest` 反映目标日期素材，`snapshot_digest` 单独反映当前工作区状态；当前快照变化不会触发历史日报重写。证据格式版本为 2，旧版本首次检查可能出现一次摘要变化。

采集返回 `evidence_file`、`report_file`、`report_mode`、`has_evidence`、来源发现状态与 `report_status`（`missing` / `new_evidence` / `up_to_date` / `edited` / `unmanaged`）。无素材时不生成日报。正文在 `daily/`，简短版后缀 `.brief.md`，详细版 `.md`。`_state/` 记录素材摘要、实际落盘正文摘要及对应版本文件的 `evidence_file`；未获覆盖授权时状态也保持不变。`save` 对不同候选返回 `review_required`，保留原文，不创建额外草稿文件。

`saved` 或 `unchanged` 表示成稿已在返回路径；`up_to_date` 表示采集摘要与已有正文状态一致，应展示该文件。不同候选一律返回 `review_required`，由 Agent 在对话中展示更新稿，用户明确覆盖后再传 `--replace`。用户模板、补充材料不会被采集摘要自动记录。

回查 JSONL 时只读取相关 `source_file`、`source_line` 周边；Cursor 和 `agy` 的数据库记录使用 `source_key` 定位。默认摘要不需要公开完整来源，用户要求核对或详细复盘时再给相关证据。

## 解析边界

Codex 支持活动和归档 JSONL，合并重复表示；fork 开始两秒内的部分旧格式用户消息视作继承上下文，无法覆盖所有重放格式。Claude 优先读项目会话，缺正文时从 history 取提问，跳过 sidechain；混合目录会话只要出现排除目录就整条排除。这些规则不能证明所有工具访问均在纳入范围内。

只读取文字消息，不读取图片、完整工具输出或 raw diff；为支持历史补写，不按文件修改时间跳过旧日志，也未实现缓存。

Cursor IDE 读取 User 目录中 workspaceStorage 与 globalStorage 的 SQLite 数据库，使用只读连接，兼容 WAL。工作区的 `composer.composerData` 与 `workspace.json` 关联项目，全局 `composerData:` 与 `bubbleId:` 提取文字消息；存在会话头列表时只纳入该列表的消息。逐条消息必须有 `createdAt` 或 `timestamp`，不使用文件修改时间或会话更新时间推断日期。

数据库消息的 `source_key` 为 `bubbleId:会话:消息` 时，在 `cursorDiskKV` 精确查询该键；包含 `:conversation:索引` 时，先按前面的原键读取 JSON，再定位 conversation 数组。只读回查必要片段并继续脱敏。

`agy` 只读解析 `conversations/*.db` 中目前可识别的会话步骤，使用各步骤的创建时间、用户输入和助手可见文字，跳过思考过程及工具输出。数据库记录使用 `source_key` 中的 `steps.idx` 回查对应行。会话没有可用的数据库用户消息时，从 `history.jsonl` 补采有会话 ID 和时间戳的用户输入。项目归属来自会话记录的工作区路径或输入历史；已知工作区跨出配置范围时跳过整条会话。需要采集其他平台或自定义路径的记录时，将可访问的数据目录填入 `sources.agy`。
