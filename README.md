# Game Merch Intake Skill (Universal / Multi-Platform / Multi-Language)

一个可复用的、与单一平台及特定本地项目完全解耦的 **游戏官方/授权周边素材处理 Agent Skill**，符合 [Agent Skills](https://agentskills.io) 开放规范，可直接用于 **Antigravity、Claude Code、Codex、Cursor、DeepSeek Harness** 等主流 AI 编程/研究助手。

A portable, platform-agnostic, multi-language Agent Skill for turning official Game merchandise announcements, store pages, or local image folders into clean, deduplicated, cropped, and structured catalogues (`manifest.json`, `items.json`, `items.csv`, `review_queue.csv`, and lossless crops).

---

## 核心特性 / Features

- **平台完全解耦（Platform-Agnostic）**：支持用户指定任意官方或授权来源平台（X / Twitter、游戏发行商直营店、Good Smile、Animate、AmiAmi、官网专题页、Bilibili、小红书、微博，或用户已下载的本地素材目录）。
- **多语言与多币种原生支持（Multi-Language & Multi-Currency）**：支持英文、日文、韩文、繁体中文与简体中文原始素材；完整保留官方外文原名、原币种（`JPY` / `USD` / `KRW` / `TWD` / `HKD` / `CNY` 等）与发售时区，不做中文中心假设。
- **自主建立图片匹配参考库**：智能体优先查找适合目标游戏的资料。2D 可用官方插画，3D 可用多角度截图、模型展示和视频，像素游戏可用精灵图与动画帧。缺少可靠来源时，会请使用者推荐资料网站或提供截图。详见[角色与外观匹配](skills/game-merch-intake/references/cataloguing.md)。
- **严谨的建档与拆款规则**：区分单买拆档、整套/盲盒/贴纸包、礼盒内含物、手办各发布阶段、演出购票特典及跨区同款合并。
- **零侵入标准输出**：内置纯 Python + Pillow 工具脚本 `merch_tools.py`（`stage` / `grid` / `crop` / `validate` / `audit`），输出开放、易导入任意数据库或 Wiki 的标准化 JSON/CSV 文件，不绑定任何私有后端或第三方表单工具。

- **可选协作**：可以利用飞书工具构建网站工单和群体审核页。[搭建思路](skills/game-merch-intake/references/incremental.md) 包含妙搭、多维表格和飞书 CLI 的接入方式，可按自己的业务自定义。

## 目录结构 / Repository Layout

```text
game-merch-universal/
├── README.md
├── LICENSE
├── .gitignore
├── plugin.json
└── skills/
    └── game-merch-intake/
        ├── SKILL.md
        ├── references/
        │   ├── incremental.md      # 增量、翻译、可选的本地协作
        │   ├── sources.md          # 跨平台来源接入与非中文素材规范
        │   ├── images.md           # 原件校验、无损拼图与商品裁切规范
        │   ├── cataloguing.md      # 建档单位、多币种、角色对应与特典规范
        │   └── output_schema.md    # 开放标准输出数据结构（JSON / CSV）
        └── scripts/
            ├── batch_audit.py      # 增量检查和角色分流
            └── merch_tools.py      # 独立工具：stage / grid / crop / validate / audit
```

## 快速开始 / Quick Start

### 1. 依赖环境
- Python 3.10+
- [Pillow](https://python-pillow.org/)（`pip install pillow`）

### 2. 在你的 AI 工具中使用
- **Antigravity / Claude Code / Codex / Cursor**：将 `skills/game-merch-intake/` 复制或链接到对应工具的 Skills 目录（或直接将本仓库作为项目内 Skill 引入）。
- **直接对话触发示例**：
  - *"用 game-merch-intake skill 处理这个本地素材目录 `./downloads/anniversary`，来源是 日本官方商城（日语），结果输出到 `./archive/2026-anniversary`。"*
  - *"用 game-merch-intake skill 下载并整理这条 X 官宣帖的新周边素材，裁切单品图并导出 `items.json` 和 `items.csv`。"*

### 3. 命令行工具速查
```bash
# 1. 校验、去重并归档原始素材，生成 manifest.json
python skills/game-merch-intake/scripts/merch_tools.py stage \
  --input "./raw_downloads" \
  --output "./work/2026-release" \
  --platform "official-shop-jp" \
  --source-url "https://example.org/shop/event" \
  --lang "ja"

# 2. 将视觉确认连续的多格主视觉无损拼接为封面
python skills/game-merch-intake/scripts/merch_tools.py grid \
  --columns 3 \
  --output "./work/2026-release/cover.png" \
  ./work/2026-release/raw/01.jpg ./work/2026-release/raw/02.jpg ./work/2026-release/raw/03.jpg

# 3. 按像素坐标无损裁切单个商品块（x1 y1 x2 y2）
python skills/game-merch-intake/scripts/merch_tools.py crop \
  --image "./work/2026-release/raw/04.jpg" \
  --box 0 120 1200 780 \
  --output "./work/2026-release/crops/acrylic_stand_hoshino.png"

# 4. 校验输出目录中的 manifest.json / items.json / crops/ / review_queue.csv 完整性
python skills/game-merch-intake/scripts/merch_tools.py validate \
  --dir "./work/2026-release"
```

### 4. 增量核查

已知图片总数时给 stage 加 `--expected 12`（示例为 12 张），使用按原帖顺序编号的素材。已有 manifest 的目录直接核查，追加原件另建批次。智能体按 [输出规范](skills/game-merch-intake/references/output_schema.md) 准备 items.json 后执行以下命令。首批省略 --against，可重复指定历史文件。

```bash
python skills/game-merch-intake/scripts/merch_tools.py audit --dir ./work/2026-release --against ./old/items.json --langs zh-CN,en,ja,ko --export ./work/2026-release/check-01
```

[增量与审核流程](skills/game-merch-intake/references/incremental.md) 描述哪些判断必须回查官帖。命令只操作本地文件，不会自动登录、合并商品、上传飞书或发布网站。

## 声明 / Disclaimer

本项目是独立的游戏周边整理工具，与游戏发行商及周边厂商无隶属关系。仓库不附带游戏素材、模型权重或商业数据库。
