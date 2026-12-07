# 社区剧场耳返排练台

音响员从舞台输入表抄录主持声源和各通道的单一上游，按台位接线表填写每台的成组预设。场务希望知道实际装上的固定版，听查时使用哪条主持声路径，散场后是否收到每一笔原记录。下一班按卷号查回当天的原件。

## 本地运行

使用 Python 3.11 标准库。完整业务回归及演示分别由以下命令运行。演示使用三份临时 SQLite 库和三个环回监听器，按剧本真实发请求，输出经过断言的音源路径、分贝提示、补件结果和重开复领结果。

```sh
python3 -B check_project.py
python3 -B -m tests.test_day
```

回档续测（受保护台位）的端到端演示由 `python3 -B resume_lab.py` 运行，未启用保护的 V1 对照仍由 `python3 -B rollback_lab.py` 运行。两者都使用临时库、真实 HTTP 回包扣留和主库备份还原。

### 保护配置与复演保留文件

受保护台无需新增启动参数：控台 `/open` 携带 `protected_desk` 即对该台启用保护，台端在其主库旁创建守护库 `<主库名>.guard.sqlite3`。守护库存放开场保护锚点和每笔已成立监听的原执，独立于传给 `--db` 的主 SQLite 文件。值班员只还原主库文件时，守护库必须原样保留；复演、备份或迁移时需同时保留该文件。守护库缺失时受保护操作返回 202，不另记或签卷，依据齐备后按原参续办。

直接运行完整 unittest 套件也可使用 `python3 -B -m unittest discover -s tests -t .`。测试会在临时目录启动独立控台、甲台和乙台，用真实 HTTP 转发重现落库后客户端失答。两台各查各库。

手工联调时在项目内创建 `.local`，生成一组本地两台凭据，再在三个终端分别启动服务。只在新本地环境执行一次凭据生成，后续重开沿用原数据库和凭据。

```sh
mkdir -p .local
python3 -B -c 'import json, secrets; from pathlib import Path; p = Path(".local"); keys = {d: secrets.token_hex(32) for d in ("A", "B")}; (p / "keys.json").write_text(json.dumps(keys), encoding="utf-8"); [(p / (d + ".key")).write_text(k, encoding="utf-8") for d, k in keys.items()]'
python3 -B -m issue.console --db .local/console.sqlite3 --keys .local/keys.json --port 8010
python3 -B -m desk.service --db .local/A.sqlite3 --desk A --key-file .local/A.key --port 8011
python3 -B -m desk.service --db .local/B.sqlite3 --desk B --key-file .local/B.key --port 8012
```

库初始化保留稿、冻版、实装与全部原执，并核对持久服务身份。启动时不导入样例。服务绑定 `127.0.0.1`，供本机协作调用。准备单、装妥原执、开场依据、监听和收尾原执是 `{kind,data,mac}` JSON 原件，控台与各台共享各自的签验密钥。随请求转交完整原件。原件号由其规范 JSON 内容确定，装妥原执的 `data.order_id` 即对应准备单号。

## 一天的接口剧本

所有请求都是带 `Content-Type: application/json` 的 POST，成功返回 HTTP 200 和 JSON。`samples/day.json` 提供接线稿和读数，`samples/two_channels.json` 示范双通道整组。字段名与样例一致。台位和每组内的通道顺序按声明保留，独立通道及诊断按标识顺序给出。`host` 或 `upstream` 可空以供暂存待修稿。发布时缺声源会报告各受阻通道，声源已声明时逐链报告回路、空上游或悬空引用。

| 步骤 | 入口及请求字段 | 状态与结果用途 |
| --- | --- | --- |
| 1 保存稿 | 控台 `/draft/save` 接 `draft, layout, presets`。`/draft` 接 `draft` | 保存当天声源、两台通道和成组预设。场务可重开读回改稿。 |
| 2 复核发行版 | 控台 `/publish` 接 `draft`。`/revision` 接 `revision_id`。`/compare` 接 `before, after` | 每条链列出起点、中继和主持声。样例乙为 `B1, A1, S`。合格才返回含 `revision_id` 的完整固定版，改稿后仍可读旧版。比较返回变更通道及组，另列主持声源与台位顺序的前后值。 |
| 3 发单 | 控台 `/session/create` 接 `session, desks`。`/issue` 接 `session, revision_id`。`/orders` 接 `session` 和可选 `round` | 场务取得 `orders`，每台各一张。开场前同版补送原单，换版使两台一起进入新发行轮。可按轮查原单，`/session` 接 `session` 查本场当前轮和开场状态。 |
| 4 装妥 | 每台 `/install` 接本站完整 `order, revision`。台端 `/install-receipt` 接 `order_id`。控台 `/install-receipt` 接 `session, receipt` | 台端整组落定和回执同事务。控台可逐台核回，`/install-receipts` 接 `session` 和可选 `round` 查该轮 `receipts`。按原单复领不重装。 |
| 5 开场 | 控台 `/open` 接 `session, receipts`，提交当轮甲乙两份装妥原执。控台 `/opening` 接 `session`。每台 `/apply-opening` 接 `basis` | 控台返回固定开场记录和按台索引的 `passes`。各台接收自己的依据才开放本站听查。台端 `/patch` 接 `session` 查本站实装、上游及锁定出处。 |
| 6 监听 | 台端 `/listen-path` 接 `session, channel`。`/listen` 接 `session, operation, channel, db`。`/listening-receipt` 接 `session, operation` | 路径查询只读。监听登记冻结实听路径和整数 dB。超过提示线才提示，70 不超 70，71 超 70。现场同号同参重投取回原序号，改参退回。 |
| 7 收尾 | 台端 `/finish` 接 `session, operation`。`/finish-receipt` 接 `session` | 收尾固定已提交的最后序号，返回 `finish` 与可实交的 `records`。乙台零读数仍须出正式收尾。收尾后读历史走查原号或收尾查询。 |
| 8 收件签存 | 控台 `/intake` 或 `/seal` 接 `session`，可带 `finishes, records` 两个数组 | 数组元素为实际交到的原件，同批可先核收尾再核记录。先交第 2 笔会欠第 1 笔，已验的第 2 笔可留存。`/seal` 齐备时返回 `status: sealed` 和 `volume_id`，欠件时返回 `status: incomplete`、`missing_finishes` 与 `missing_sequences`。 |
| 9 复领 | 控台 `/volume` 接 `volume_id` | 按原字节返回固定发行、按台存放的准备原单、开场依据、装妥原执、收尾和台内原序。可在同库重开后查回。 |

例如可保存样例稿再发布，后续把响应 JSON 传给下一步接口。

```sh
python3 -B -c 'import json; p = json.load(open("samples/day.json", encoding="utf-8")); print(json.dumps({k: p[k] for k in ("draft", "layout", "presets")}))' > .local/draft.json
curl -fsS -H 'Content-Type: application/json' --data-binary @.local/draft.json http://127.0.0.1:8010/draft/save
curl -fsS -H 'Content-Type: application/json' --data '{"draft":"matinee"}' http://127.0.0.1:8010/publish
```

## 业务错误与提交边界

请求形状错误和非法读数返回 400。读数为整数，布尔值、空值、小数和数字字符串均拒绝，计算无舍入。未知稿、冻版、台内通道、只读原执或卷号返回 404。拓扑发布失败返回 422、`invalid_routes` 和 `diagnostics`。业务状态冲突返回 409，错误体含 `error` 和相应台位、场次或欠件详情。

开场和改发在控台同一个写入边界内裁决。旧轮原执仍可核入自己的轮次，同版的其他轮次不能借用。锁定后的迟到装妥首办退回，历史装妥复领只读。台端原号、序号和原执在同一次提交固定，监听与收尾竞争同一个本地写入边界。提交返回前失答可按原号或只读接口核回。收件以已经核实的本站收尾为序号上界，支持同件重交，错场和同台同序异件整批退回，之前已验的材料保留。收到收尾点本身只确认范围，收到全部范围内的原件才可签卷。
