# 开放标准输出数据结构（Schema）

本 Skill 不绑定任何私有后端或本地目录，每次处理在用户指定的 `<output_dir>` 下生成以下自包含、可移植的产物：

```text
<output_dir>/
├── manifest.json          # 来源元数据与全部原图清单（由 merch_tools.py stage 生成）
├── items.json             # 本批结构化商品与期次档案（核心机器可读产物）
├── items.csv              # 扁平化商品总表（方便 Excel / Google Sheets / 人工快速审阅）
├── review_queue.csv       # 存在实质歧义的待人工复核清单（无待核项时可为空表或仅含表头）
├── cover.png              # 可选：拼接或选定的期次主视觉封面
├── raw/                   # 校验并去重后的高清原始素材文件（01.jpg, 02.png, ...）
└── crops/                 # 按商品块无损裁切的商品图片
```

## 1. `items.json` 结构规范

```json
{
  "schema": "game-merch-batch/1",
  "generated_at": "2026-06-01T12:00:00Z",
  "source": {
    "platform": "official-shop-jp",
    "url": "https://example.org/shop/event",
    "lang": "ja",
    "region": "JP",
    "publisher": "Example"
  },
  "period": {
    "id": "2026-06-anniversary",
    "month": "2026-06",
    "regions": ["JP"],
    "titles": {
      "ja": "ゲーム 6周年記念グッズ",
      "en": "Game 6th Anniversary Merch",
      "zh-CN": "游戏日服6周年纪念周边"
    },
    "cover": "cover.png",
    "sale_windows": [
      {
        "type": "preorder",
        "channel": "Example OFFICIAL SHOP",
        "start": "2026-06-01T12:00:00+09:00",
        "end": "2026-06-30T23:59:00+09:00",
        "note": ""
      }
    ]
  },
  "items": [
    {
      "id": "item-001",
      "type": "merch",
      "category": "Acrylic Stand",
      "titles": {
        "ja": "アクリルスタンド ホシノ",
        "en": "Acrylic Stand - Hoshino",
        "zh-CN": "亚克力立牌-星野"
      },
      "regions": ["JP"],
      "prices": [
        { "amount": 1650, "currency": "JPY", "unit": "pc", "tax_note": "tax_included" }
      ],
      "price_status": "confirmed",
      "acquisition": "",
      "splittable": false,
      "characters": [
        { "name": "Hoshino", "zh": "星野", "ja": "ホシノ", "ko": "호시노", "skin": "" }
      ],
      "variants": [],
      "contents": [],
      "events": [
        {
          "type": "preorder",
          "date": "2026-06-01",
          "end": "2026-06-30",
          "channel": "Example OFFICIAL SHOP",
          "source_url": "https://example.org/shop/event"
        }
      ],
      "images": [
        {
          "file": "crops/item-001_hoshino_stand.png",
          "role": "main",
          "source_raw": "raw/04.jpg",
          "crop_box": [0, 120, 1200, 780]
        }
      ],
      "needs_review": false,
      "review_note": ""
    }
  ]
}
```

### 字段枚举建议
- `type`：`merch`（常规商品） / `bonus`（特典/满赠） / `figure`（手办/模型/粘土人） / `giftbox`（礼盒/套组） / `prize`（一番赏/抽赏） / `publication`（书籍/画集/设定集） / `concert_ticket_bonus`（演出购票特典）
- `price_status`：`confirmed` / `not_sold_separately` / `tba` / `unknown`
- `currency`：ISO 4217 三位代码（`CNY` / `JPY` / `USD` / `KRW` / `TWD` / `HKD` / `EUR` 等）

## 2. `items.csv` 推荐列头

`id,type,category,title_source,title_zh,title_en,title_ja,title_ko,regions,price,currency,unit,price_status,characters,sale_start,sale_end,crop_file,source_url,needs_review`

## 3. `review_queue.csv` 列头

`item_id,title,issue_type,question,candidates,image_file,source_url`

## 4. 对接已有数据库（可选）

如果用户已有本地图鉴仓库或 Wiki 数据库，可在完成本标准输出并经 `merch_tools.py validate` 校验通过后，再按目标仓库的导入脚本将 `items.json` 映射合并，不反向污染本 Skill 的通用性。

## 5. v2.1 增量检查（沿用 batch/1，字段可选）

命令从技能目录运行。先完成原件归档、读图和 items.json。stage 不覆盖 manifest。指定 --expected 时只接受 1..N 的数字文件名，可有前导零。按数字排序，重复图在 duplicates 保留原 index 和 duplicate_of，不给后续原件重编号。未指定总数只记录目录顺序，不能据此证明全图。--in-place 要求输入输出为同一目录。

```bash
python scripts/merch_tools.py audit --dir batch --against prior/items.json --langs zh-CN,en,ja,ko --export batch/check-01
```

- 在 manifest 的 files 记录上填 role 和 note。未关联的 product_sheet、bonus、photo 需有排除说明。裁切用原件相对路径 source_raw、crop_box 和从零起的 frame。核查比较原始像素，拼接图或缩放图不要标为单图无损裁切。
- 商品可加 issuer、sku（字符串）。匹配按稳定 ID、发行商与 SKU 组合、各语言规范化同名找候选。--against 只接受同格式 items.json，可多次传入；另查批内冲突。原始来源与历史主库的 ID 体系必须另行核对。
- period 可加 canonical_event_id、aliases、event_types、mapping_source_url。商品 events 中每次发行单独一条，例子如下，日期与链接均为测试数据。

```json
{"type":"resale","region":"HK","period_id":"example-hk","channel":"展会","date":"2026-06","source_url":"https://example.org/event","image_file":"raw/04.jpg","prices":[{"currency":"HKD","amount":60,"unit":"pc"}],"labels":{"zh-CN":"展会复售","en":"Convention resale"}}
```

- 销售类型 sale、onsite、online、preorder、resale、restock。时间用实际精度，未知留空。--langs 检查期次名、商品名、含渠道或备注的事件 labels 是否有目标语文本，不能判断翻译准确性或网站挂载。多条销售记录时 CSV 的单一时间区间留空，以 JSON 为准。
- 角色不确定可写 `"needs_review":true,"review_types":["角色待核"],"review_note":"左二是哪位？","candidates":["星野","晴空"]`。混合问题把其他问题一并列入 review_types。候选为字符串数组，不直接写入已确认角色。
- 不传 --export 时只打印报告。传入全新目录生成 items.csv（增加 title_ko）、review_queue.csv、role_only.csv 和 audit.json。纯角色表是总待核表的子集，要求有图片、问题和单一角色待核类型。图片路径都相对批次根目录。复核后将确认的两份标准 CSV 交付到批次根目录，保留人工修订，不覆盖旧表。校验错误返回非零且不导出。警告、候选和缺译需单独查看，ok 仅表示未发现硬错误。
