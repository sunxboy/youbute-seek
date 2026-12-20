# Youbute Seek

从 YouTube 海量视频中筛选“高信噪比、反教条、具备一线工程指导价值”的深度内容。

## 三大轨道

- **Track A｜敏捷实战与需求工程**：锚点 Kent Beck、Mike Cohn；拓展 Jeff Patton、Dave Farley、Gojko Adzic、Martin Fowler、Allen Holub、Teresa Torres。用户故事拆分、需求发现与价值对齐、小步迭代、TDD/重构、工程纪律、去仪式化的真敏捷。
- **Track B｜软件设计与复杂度管理**：锚点 John Ousterhout；拓展 Rich Hickey、Casey Muratori、Neal Ford、Mark Richards、Mark Seemann、Scott Wlaschin、Vlad Khononov。深模块设计、降低认知与系统复杂度、抽象边界、架构权衡、反过度设计与反教条。
- **Track C｜硬核 AI 编程与智能体工程**：锚点 Matt Pocock；拓展 Simon Willison、IndyDevDan、AI Engineer 频道嘉宾、Steve Yegge、Harper Reed、Boris Cherny、Dex Horthy。AI Coding 实战工作流、Coding Agents 工程规范、Context Engineering、测试与验证闭环、AI 时代的代码设计与重构。

## 硬性过滤

- 只收深度演讲、实战演示、资深从业者深度访谈或专题剖析。
- 时长：A/B 优先 15–75 分钟；C 优先 10–150 分钟（极高密度实操可放宽到 8 分钟以上）。C 轨 150 分钟上限是 2026-12-01 用户确认的：锚点人物的深度长访谈多在 90 分钟以上。
- 必须有具体工程案例、代码/流程对比、决策权衡或可复用方法论。
- 排除：Shorts 及 <6 分钟碎片视频；AI 新闻速报、跑分对比、工具发布通稿、“程序员已死”类标题党；零基础入门课、抄代码教程、“5 分钟零代码建站”玩具 Demo；背 Scrum 考题、背敏捷仪式、背设计模式定义。

## 评分（四维各 1–5 分，总分 20，仅保留 ≥15 分）

1. 第一性原理深度
2. 实战可迁移性
3. 信噪比与原创洞见
4. 主题契合度

## 用法

```bash
# 默认：三大轨道各筛 2-3 条近 12 个月高分视频
python3 scripts/seek.py --track all --months 12 --per-track 3

# 只筛某一个轨道
python3 scripts/seek.py --track A --months 12 --per-track 3

# 经典长尾演讲（不限 12 个月）
python3 scripts/seek.py --track B --classic --per-track 3

# 指定主题
python3 scripts/seek.py --track C --query "context engineering coding agents" --per-track 3

# 评估用户给出的候选链接（同样走硬过滤和评分）
python3 scripts/seek.py --urls https://www.youtube.com/watch?v=XXXX https://www.youtube.com/watch?v=YYYY
```

脚本只做检索、去重、硬过滤和元数据富化，输出 `candidates.json`；四维打分由 Muse 读描述、章节和字幕摘要后人工打分，≥15 分才推荐。

输出记录同时是链式流水线（seek → archive → dub → publish → D1）的 manifest：以 `video_id` 为全局主键，含 `youtube_url`、`language`、`chapters`（含 `start_time` 的对象列表，另保留 `chapter_titles` 纯标题列表）、`needs_split`（>40 分钟为 true，仅为遗留时长标记，不触发分集/合集拆分；拆分只是归档存储，下游用完整本地文件）、`state: "candidate"`、`tags` 与 `chapters` 原样透传 yt-dlp 元数据（无则显式 `[]`，不编造、不截断）、`skill_versions` 版本快照，`score`/`subscores` 为 null 占位由打分后填入。契约与幂等规则（查 D1 状态、认领、发布回写）见 `SKILL.md` 的「Pipeline handoff / Task Manifest 契约」一节。URL 模式的时长上限为 150 分钟（>75 分钟保留并标记，不再误杀长访谈）。

输出格式见 `SKILL.md`：按总分从高到低，每个推荐含英文原题 + 中文意译、作者/频道/时长/发布时间、所属轨道、评分明细、至多 3 条核心洞见、推荐理由（与 Kent Beck / Mike Cohn / Ousterhout / Matt Pocock 的共振或互补点）。YouTube 链接默认给纯文本 URL，方便复制。

## 依赖

- `yt-dlp`：优先用 `~/workspace/venvs/ytsearch/bin/yt-dlp`，否则用系统 `yt-dlp`。
- 被 YouTube 风控挡住（bot check / 429）时停下来向用户要新鲜登录 cookies，不要用标题猜测打分，也不要降级交差。

## Evolution log（7 天反馈）

入选/配音/发布后，把结果按同一 `video_id` 追加进 `runs/evolution_log.jsonl`，发布约 7 天后再补一条带数据（播放、完播、评论）的 retro，用真实结果校准打分口味：

```bash
python3 scripts/seek.py evolution-log --video-id <id> --outcome published --note "7d: 播放 ok" --days-since-publish 7 --metrics-json '{"plays_7d": 1200}'
```

## License

MIT
