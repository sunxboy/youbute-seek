# Changelog

## 1.2.1 — 2026-12-20（分集/合集旧表述清理）

纯文档/措辞同步，检索与打分行为不变：

- 删除「>40 分钟建议按 chapters 切 15–25 分钟分集、归档与配音在同一切点切」的旧指引（SKILL.md manifest 契约、README）：拆分只是归档存储手段（youtube-to-gdrive-archive 的 >500MB/450MB 安全目标/`_part01…` 规则，RAW 与 PUSH 同口径），下游配音/发布一律用完整本地文件，不按时长或 chapters 生成分集/合集。
- `needs_split` 字段保留兼容既有 manifest 读者，但明确降为遗留时长标记（>2400s 为 true），不触发任何拆分动作；chapters 原样透传、不截断，只作结构元信息，不作分集切点。
- skill.yaml / seek.py `SKILL_VERSION` / SKILL.md 示例版本快照升 1.2.1，脚本注释与 hard_filter_note 措辞同步；测试版本断言同步。历史版本条目保留原文。

## 1.2.0 — 2026-12-13

对齐 Gemini 2026-12-13 建议（英文视频中文化配音流水线完善）：manifest 透传
章节/标签、版本快照、7 天反馈回路。检索与打分行为不变（≥15/20、Track C
上限 150 分钟、纯文本 URL）。

- `clean()` 新增 `tags`：原样透传 yt-dlp 元数据；缺失/null/非列表时显式
  `[]`，绝不从标题/描述编造。`chapters` 同理显式空列表，且取消此前 20 条
  截断——靠后的章节边界是下游分集切点，截断会丢切点。
- 每条 manifest 记录与顶层 payload 新增 `skill_versions` 快照
  （`{"youbute-seek": "1.2.0"}`）；调用方已知兄弟技能版本时可合并，
  seek 不猜自己不拥有的版本号。
- 新增 evolution_log：`scripts/seek.py evolution-log` 子命令 +
  `append_evolution_log()`/`read_evolution_log()`，把 picked/dubbed/
  published 结果与 7 天 analytics note/metrics 按 `video_id` 追加到
  JSONL（默认 `runs/evolution_log.jsonl`）；校验 id/outcome，坏条目拒绝
  写入。用真实结果校准打分口味；D1 仍是状态真相源，日志只是反馈数据。
- SKILL.md manifest 示例与契约说明同步，新增「Evolution log / 7 天反馈
  回路」一节；README 同步；skill.yaml 版本 1.2.0。
- 测试 13 → 22：tags/chapters 透传与显式空、>20 章节不截断、
  skill_versions 快照、evolution_log 追加/读取/校验拒绝/CLI。

## 1.1.0 — 2026-12-08

依据 Gemini 工作流评估（软件流程自动化 / 配音流水线质量评估）的 V1 改进建议，
把 seek 从"只输出推荐列表"升级为链式流水线（seek → archive → dub → publish → D1）
的契约化入口。检索与打分行为不变：仍只保留 ≥15/20，Track C 上限仍为 150 分钟，
YouTube 链接仍给纯文本。

- SKILL.md 新增「Pipeline handoff / Task Manifest 契约」一节：每个入选视频输出一条
  以 `video_id` 为全局主键的 manifest 记录（含 `youtube_url`、`title_zh`、四维子分、
  `language`、`state`、`needs_split`、`chapters`），并写明链式执行的幂等规则——
  取 TopN 前先查 D1 状态（已 dubbed/published 跳过，processing 且租约未过期跳过）、
  开始处理时置 `processing` 认领防并发、发布成功后立即回写 `published` +
  `publish_url` 再做 Drive 同步、同步失败只重试同步绝不重发。seek 本身不直接写 D1，
  除非用户明确要求链式执行，且经 dubbing-queue / youtube-cloudflare 技能操作。
  >40 分钟视频标记 `needs_split`，建议按 chapters 切 15–25 分钟分集。
- `scripts/seek.py` 的 `clean()` 输出增加 manifest 友好字段：`youtube_url`
  （与旧 `url` 并存）、`language`（enrich 有则取，无则 null，不猜）、`chapters`
  改为含 `title` + `start_time` 的对象列表（同时保留 `chapter_titles` 纯标题列表
  兼容旧读法）、`needs_split`（时长 >2400s）、`state: "candidate"`、
  `score`/`subscores` 为 null 占位（脚本不打分，由 agent 读证据后填）。
- 修复 URL 模式时长上限 bug：此前 >4500s（75 分钟）一律丢弃，与 Track C
  150 分钟上限矛盾，用户点名的长访谈会被误杀。改为 >9000s 才丢弃，
  >4500s 保留并在 `hard_filter_note` 中标记。
- 新增 `tests/test_seek.py`（unittest，无第三方依赖）：覆盖 `duration_ok` 边界、
  `clean()` 的 manifest 字段与 chapters 结构、`needs_split` 阈值、
  `video_id_from_url`。
- skill.yaml 增加 `version: "1.1.0"`；README 同步 manifest 输出说明。

## 1.0.0 — 2026-12-01

首版：三大轨道（A 敏捷/需求、B 设计/复杂度、C AI 编程/智能体）检索、硬过滤、
四维打分（≥15/20 保留）。2026-12-02 修复 egress CA 自愈（seek.py）。
