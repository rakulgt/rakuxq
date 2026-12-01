# RakuXQ API v1

官方托管地址：`https://xq.rakubank.com`。视觉客户端默认调用完整 JSON 接口
`POST /v1/recognitions`，仅在 `status` 为 `accepted` 时消费 `fen` 字段。RakuXQ Lab 网站内
研究永久免费且无需 Key；面向程序的 `/v1/solutions`、`/v1/analyses` 与 `/v1/solve` 仍是
独立鉴权的远程接口，六分钟临时 Key 和普通识别 Key 当前返回 `403 ENGINE_ACCESS_DENIED`。

## 协议与显式确认

正式规则见 `/terms`、`/privacy`；`/legal/versions` 列出不可变历史版本，`/legal/1.0/terms.txt` 与 `privacy.txt` 提供正文下载。浏览不产生接受记录。

`GET /api/legal/status` 返回版本、正文 SHA-256、是否已确认和训练采集开关。官网在首次服务器分析或领取测试 Key 前显示未预勾选的确认框；取消不发送棋局，本地走棋仍可使用。确认凭据为 HttpOnly Cookie，不包含原图、FEN 或明文 Key。

程序调用者可在明确向实际使用者展示并获得确认后，以有效 Key 调用 `POST /v1/legal/acceptance`，JSON 字段如下；版本及哈希必须来自最新状态接口，不可硬编码旧正文：

```json
{"version":"1.0","terms_sha256":"<status 中的值>","privacy_sha256":"<status 中的值>","accepted":true,"training_license":true}
```

这不是以程序代替使用者作出同意。旧 Key 和历史调用不被自动视为接受；现有识别/解题接口不新增必填参数，也不扩大 Key 权限。当前 `training_collection_enabled=false`，没有启动训练采集。授权凭据与短期审计、公开统计独立保存，最长三年；原图仍最多十二小时。

## 标准 FEN 网页入口

任何两字段或六字段中国象棋 FEN 都可以直接拼接到固定前缀，打开 RakuXQ Lab：

```text
https://xq.rakubank.com/fen/3aka3/9/9/4C4/4n4/9/9/4C4/9/4K4%20w
```

地址只需要把 FEN 中的空格编码为 `%20`；浏览器与 Apple 快捷指令通常会自动完成。网页也兼容
`/#/<FEN>` 和 `/lab?fen=<FEN>`。两字段输入会在需要调用引擎时规范化为六字段形式。Lab
网页内分析不需要 API Key；远程 API 的 Key 必须继续通过 `Authorization` 或 `X-API-Key`
请求头传递，禁止加入 URL。

## 免费 RakuXQ Lab 与远程 API 的边界

访问 [`/lab`](https://xq.rakubank.com/lab) 可以免费走棋、打谱、复盘、请求最佳着法或开启红黑方
自动行棋，不收费且不要求 Key。浏览器内部使用不进入 OpenAPI 的 `POST /api/lab/analyses`：只接受
同源网页请求，默认只算首选 3000 毫秒；单招最多 9000 毫秒，明确选择两招时首选最多 8000 毫秒加备选最多 1000 毫秒，并受独立 IP 频率和并发保护。该入口不承诺远程 API 的
稳定调用契约，不应用于脚本、快捷指令或第三方系统。

程序化调用继续使用 `/v1/*` 并按本页“鉴权与有效期”传 Key。未来可能收费的只是这些远程托管
接口；网站上的 RakuXQ Lab 保持免费。

## 鉴权与有效期

官方托管服务的识别接口要求每位客户使用独立 API Key，二选一传入：

```http
Authorization: Bearer <api-key>
```

或：

```http
X-API-Key: <api-key>
```

未提供或无效 Key 返回 `401`，已吊销或过期 Key 返回 `403`。过期响应包含
`API_KEY_EXPIRED` 以及续费信息：微信 `lgtqcn`，`39 元人民币/年`。明文 Key 只在
签发时显示一次，服务端只保存 SHA-256 哈希。

官网 [`/developers`](https://xq.rakubank.com/developers) 可匿名申请测试 Key。测试 Key 随机生成、
明文只显示一次、有效期 6 分钟且不可续期；同一来源在有效期内不能重复领取。领取入口不保存原始
IP，只保存服务器秘密加盐后的不可逆 HMAC 指纹。使用测试 Key 上传的图片仍遵循下文 12 小时
短期审计政策。长期或生产调用请使用独立年度 Key。

## `GET /healthz`

返回服务与识别 provider 是否就绪。`status=degraded` 表示 HTTP 服务可用但模型不可用。

## `GET /api/public/stats`

无需 API Key。返回历史累计成功交互数、自动通过数、最近 720 小时汇总、30 天每日趋势、匿名
国家聚合和第一页事件。事件只包含 `occurred_at`、`status`、`location`、`fen`、`recommended_move`、`confidence`、
`duration_ms`；不包含原图、Key/Key ID、原始 IP、文件名、请求 ID 或设备信息。单条事件最多
保留 720 小时且总量最多 100,000 条，历史累计数字继续保留。

## `GET /api/public/events?limit=50&cursor=...`

无需 API Key。按时间倒序返回匿名事件页；`limit` 为 `1–100`，首次调用省略 `cursor`，后续把响应
中的不透明 `next_cursor` 原样传回。`has_more=false` 表示已到当前保留窗口的最早记录。游标不含
请求 ID，允许官网逐页遍历最多 100,000 条当前明细。`location` 是本地数据库对请求 IP 的近似推断；
只包含 `country_code` 和 `country`，不包含原始 IP、地区、城市或坐标，无法定位时为 `null`。
VPN 与运营商出口可能影响国家判断。`duration_ms` 只表示图片到达应用后的视觉识别阶段：图像解码、
棋盘定位、90 格分类和后处理；不包含客户端上传、鉴权、响应发送或 NNUE 出招计算。

`recommended_move` 是该次成功融合调用已算出的中文最佳着法，例如 `炮二平五` 或 `马8进7`，
不含优势、评分和 KO。仅识别、解题失败、已终局和缺少历史答案的记录为 `null`；它不是新增的
免费解题入口。服务端将招法关联到同一条 FEN 记录，不增加交互计数、不额外运行引擎，保留期
与该行一致。升级会从仍在 12 小时审计池中的匹配成功响应补齐答案，不重新计算老局面。

## `POST /api/public/trial-keys`

无需 API Key，也不需要请求体。成功时返回一次性可见的 `api_key`、`expires_at` 和
`expires_in_seconds=360`，响应强制 `Cache-Control: no-store`。同一来源已有有效临时 Key 时返回
`429 TRIAL_KEY_ALREADY_ACTIVE`；服务容量达到保护上限时返回 `503`。

## `POST /v1/recognitions`

请求为 `multipart/form-data`：

- `image`：必填，当前支持 JPEG、PNG、WebP；Apple 快捷指令建议先转换为 JPEG。
- `side_to_move`：只有 `red|w|%20w` 与 `black|b|%20b` 会明确固定行棋方；参数缺失、
  空字符串、`unknown`、`auto`、拼写错误或其他任意值全部进入自动判断。自动判断采用
  “原图下方是正在求助的我方”规则：红帅在下推断红方走，黑将在下推断黑方走。
  `%20w/%20b` 专门兼容需要把同一菜单值直接拼入棋谱 URL 的 Apple 快捷指令。
- `orientation`：`auto|red_bottom|black_bottom`，默认 `auto`。

响应状态：

- `accepted`：置信度和局面校验通过。
- `review_required`：存在未知格、低置信度或阻断性局面警告。

核心位置字段：

- `piece_placement`：仅包含 10 行棋子布局。
- `fen`：面向快捷指令与棋谱网站的简化值，严格为
  `piece_placement + 一个真实空格 + w/b`，例如 `4k4/9/.../5K3 w`。
- `full_fen`：为后续引擎保留的完整六字段形式，例如 `4k4/9/.../5K3 w - - 0 1`。

自动行棋方只比较原始上传图片中唯一帅和唯一将的像素中心 Y 坐标，不使用棋盘网格行号；因此角点恢复、透视校正、180 度旋转和方向规范化都不会改变行棋方结论。
成功时响应 `side_to_move` 直接为 `red` 或 `black`，增加 `SIDE_TO_MOVE_INFERRED_FROM_BOTTOM_KING`，
并在 `prediction.metadata.side_to_move_inference` 保留两枚主帅的原图像素中心、网格坐标和推断理由。主帅缺失、重复、缺少原图中心或中心高度相同时，
响应为 `review_required`，`side_to_move=unknown`，警告为 `SIDE_TO_MOVE_AUTO_UNRESOLVED`。

调用方应当使用以下等价逻辑：

```text
if response.status == "accepted":
    result = response.fen
else:
    result = ""
```

不要在 `review_required` 时仅因 `fen` 字段非空就自动进入 NNUE 计算。
未找到棋盘或无法解码图片时，接口直接返回非 2xx 错误；`rejected` 状态保留给后续可审计拒识响应。

局部棋盘遵循项目约定：将完整 9×10 网格投影回原图后，交叉点中心位于画面外的格子默认无子。响应通过以下字段披露规则补空：

- 顶层 `assumed_empty_cells`：按最终 FEN 方向给出 `{rank,file}` 坐标。
- 顶层 `grid`：应用全部“默认空”规则后的最终 10×9 局面。
- `prediction.cells[].visible=false` 与 `assumed_empty=true`：标记单格来源。
- `prediction.cells[].raw_symbol`：保留规则覆盖前的模型原始候选，便于审计。
- `prediction.cells[].refinement` 与 `raw_confidence`：披露同图视觉原型纠正及纠正前置信度。
- `warnings` 包含非阻断警告 `UNSEEN_CELLS_ASSUMED_EMPTY`。

已经进入画面但模型原始类别为未知 `x` 的格子，按产品规则补空，原因记录为 `visually_uncertain`，并增加非阻断警告 `UNCERTAIN_CELLS_ASSUMED_EMPTY`。低置信度的明确棋种不再自动补空：provider 会尝试用同图中高置信、同色棋子作为视觉原型进行保守纠正，成功时增加 `SAME_IMAGE_PROTOTYPE_REFINEMENT`，并在 `prediction.metadata.prototype_refinements` 中保存原类别、纠正类别、相似度、次优相似度及原型坐标；无法纠正时保留候选并返回 `review_required`。帅、将棋子区域的颜色键点只用于审计诊断，`camp_color_diagnostics` 保留候选和距离但固定 `applied=false`，不会改写任何棋子阵营。帅、将身份永不互换；当唯一帅在上方九宫、唯一将在下方九宫且旋转严格改善合法性时，服务旋转整盘坐标并增加 `SEMANTIC_ORIENTATION_ROTATED`，方向依据保存在 `prediction.metadata.semantic_orientations`。如果四角物理定位合法但 A0/A8/J0/J8 语义顺序导致阻断性局面异常，provider 仅尝试无镜像的有限旋转候选；唯一合法且置信度达标时增加 `CORNER_ORDER_RECOVERY`，并在 `prediction.metadata.corner_order_recovery` 中记录触发原因、候选警告、选中方向和额外推理次数。候选不唯一或置信度不足时仍返回 `review_required`。部分棋盘中低置信空位采用单独的放宽门槛，触发时增加 `PARTIAL_EMPTY_CONFIDENCE_RELAXED`。棋盘延伸到画面外时，竖屏快速路径会自动恢复双尺度定位。

完整棋盘的常规棋盘定位与联合自动放行门槛均为 `0.45`；部分棋盘、画外补空或画面内未知格补空的对应门槛为 `0.30`。明确识别出的棋子仍须达到 `0.75`，不会因为允许遮挡格默认为空而降低棋种可靠性。

对于没有补空的完整棋盘，如果定位模型的最低角点分数处于 `0.30–0.45`，服务不再仅凭这一项机械拒绝：只有所有明确棋子的最低置信度不低于 `0.90`、所有空位的最低置信度不低于 `0.80`、帅将和行棋方可确定且局面没有阻断性违法时，才以强内容证据自动放行，并增加 `STRONG_CELL_EVIDENCE_RELAXED_BOARD_CONFIDENCE`。实际使用的 `standard`、`partial_board`、`strong_cell_evidence` 或 `corner_order_recovery` 档位，以及实测值和生效阈值，记录在 `prediction.metadata.acceptance_gate`。`/v1/solve` 无论成功或需要复核都提供顶层 `display_text`，便于快捷指令始终给用户反馈。

## `POST /v1/fen` 兼容接口

参数与识别接口相同。仅在结果为 `accepted` 且行棋方已知时返回 `text/plain` 简化 FEN，格式
严格为 `piece_placement + 空格 + w/b`；否则返回非 2xx JSON 错误。此端点仅作兼容保留；
新客户端应使用 `/v1/recognitions`。

成功响应同时包含以下可审计响应头：

- `X-RakuXQ-Request-Id`：本次识别请求 ID。
- `X-RakuXQ-Provider`：实际执行识别的程序 provider。
- `X-RakuXQ-Model-Version`：实际模型版本；正式部署不得使用 `unverified`。
- `X-RakuXQ-Warnings`：包括部分棋盘补空等非阻断警告，无警告时为 `none`。
- `X-RakuXQ-Assumed-Empty-Cells`：用 `rank,file` 列出规则补空位置，无补空时为 `none`。
- `X-RakuXQ-Assumed-Empty-Details`：用 `rank,file:reason` 区分 `out_of_frame` 与 `visually_uncertain`。

服务没有人工或大模型兜底路径。模型未就绪时必须返回 `503`，不能根据文件名、历史答案或手工输入返回 FEN。

### 延迟诊断

图片接口响应包含标准 `Server-Timing`：`auth` 表示鉴权时间，`receive` 表示鉴权后到完整收到
请求体的时间，`app` 表示请求体完整后到响应头就绪的应用处理时间。官方托管服务的 12 小时
短期审计还记录 `authentication`、`request_receive`、`application`、`response_send` 和 `total`
五段毫秒值，并标明请求体是否完整。
这些指标不包含 API Key、IP、文件名、设备信息或其他客户标识。

## `POST /v1/analyses`

将已经确认的中国象棋 FEN 提交给可配置的本地引擎。请求体为 JSON：

```json
{
  "fen": "3aka3/9/9/4C4/4n4/9/9/4C4/9/4K4 w",
  "movetime_ms": 3000
}
```

`fen` 可以使用 RakuXQ 两字段简化形式或六字段形式；服务端发送给引擎前统一转换为六字段。
`movetime_ms` 是首选预算，默认 3000；保留 50–10000 毫秒输入兼容范围，实际单招上限 9000、双招首选上限 8000。
`max_candidates` 缺省、`null`、空字符串、`auto` 或 `1` 均只搜索首选；明确传入 `2` 才搜索备选。
接受数字 1/2 和字符串 "1"/"2"，其他值返回 422（包括 0、3、布尔值和小数）。
双招备选预留首选预算的三分之一且最多 1000 毫秒，总搜索预算不超过 9000。接口返回 ICCS 最佳着法、ponder、主要变化、
深度、节点、耗时和引擎/权重身份。

所有引擎入口先完成单招搜索；仅 `max_candidates=2` 时冻结首选，再用短阶段核验备选（不是连续两步）。
`recommendations: [{move: {iccs, from, to, notation}, score, depth, pv, pv_notation}]`，最多两项，
终局为空；原 `best_move`、`score`、`depth`、节点与 PV 始终指第一轮首选，`time_ms` 表示两阶段总耗时。
备选须是另一合法着法，短阶段必须找到包含首选的同深度精确比较对，分差默认不超过 150 个引擎评分点；
还会与更深首选作保守的分差与杀棋检查。两轮的搜索深度并不相同，每项独立披露 `depth`，不能当作同等精度。无可靠备选时只有一项；
`alternative_omitted_reason` 解释为 `only_legal_move`（唯一合法）、`score_gap`（差距过大）、
`mate_outcome`（杀棋结果退化）、`insufficient_search`（比较证据不足）、`budget_exhausted`（备选预算不足）
或 `alternative_failed`（备选失败但首选保留）；默认单招为 `not_requested`，有两招及终局时为空。
`display_text` 在两招时为 `首选：… 红优 N；备选：… 红优 M`，单招保持原格式。融合接口的
`analysis.recommendations` 与顶层 `display_text` 同步包含该信息，快捷指令无需增加字段解析。
`search` 披露两阶段预算和实际耗时，以及短阶段的 `comparison_depth`、`comparison_primary_score`；
顶层首选评分仍来自较深的第一轮。默认单招 `strategy=primary_only`，双招为 `primary_then_alternative`。
上传、识别、排队和传输不属于搜索预算；极端调度/故障也不是
毫秒级硬截止保证。一次请求仍只返回一个最终 JSON，不分阶段推送。当前 FEN 不含走棋历史，因此这不是
长将/长捉判罚或避免重复的完整实现。详见 [候选规则](engine.md#candidate-moves)。

评分始终以红方为固定视角，与当前行棋方无关：`score.value` 的正整数表示红优，负整数表示黑优，`0` 表示近似
均衡。面向人的 `score.display` 使用 `红优 186`、`黑优 243`、`均势 0`；强制杀棋使用 `红方 KO(N)` 或
`黑方 KO(N)`。`value` 始终保留带正负号语义的整数，便于程序比较，显示层则不要求用户解释正负号。

## `POST /v1/solutions`

这是面向 Apple 快捷指令和第三方程序的正式 `FEN → solution` 契约。请求使用 JSON：

```json
{
  "fen": "3aka3/9/9/4C4/4n4/9/9/4C4/9/4K4 w",
  "time_ms": 3000
}
```

`time_ms` 是可选首选预算；不传时默认 3000 毫秒，兼容范围为 50–10000，实际单招最多 9000、双招首选最多 8000。
`max_candidates` 与分析接口相同，默认/`auto` 为 1，明确填 2 才为备选最多另用 1000 毫秒。
超过实际首选上限的请求会披露 `primary_budget_capped=true`；
`search.effective_time_ms` 表示两阶段预留的总预算，而不再仅表示首选预算。正常响应示例：

```json
{
  "status": "accepted",
  "fen": "3aka3/9/9/4C4/4n4/9/9/4C4/9/4K4 w",
  "full_fen": "3aka3/9/9/4C4/4n4/9/9/4C4/9/4K4 w - - 0 1",
  "side_to_move": "red",
  "best_move": {
    "iccs": "e6e8",
    "from": "e6",
    "to": "e8",
    "notation": "前炮进二"
  },
  "score": {
    "type": "mate",
    "value": 2,
    "perspective": "red",
    "display": "红方 KO(2)",
    "bound": null
  },
  "display_text": "前炮进二 红方 KO(2)",
  "pv": ["e6e8", "f9e8", "e0f0"],
  "pv_notation": ["前炮进二", "士6进5", "帅五平四"],
  "search": {
    "requested_time_ms": null,
    "effective_time_ms": 3000,
    "primary_budget_ms": 3000,
    "alternative_budget_ms": 0,
    "total_budget_ms": 3000,
    "max_candidates": 1,
    "primary_budget_capped": false,
    "default_applied": true,
    "actual_time_ms": 112
  }
}
```

红方中文着法使用中文数字，例如 `炮八平五`；黑方使用阿拉伯数字，例如 `马8进7`。同一路
同类棋子自动使用“前、后、中”等消歧。引擎提前确认绝杀或无合法变化时可以早于时间预算返回，
因此 `actual_time_ms` 不一定等于 `effective_time_ms`。

被将军、临近绝杀或只有唯一合法着法均会继续计算。`position` 给出 `side_to_move`、`in_check`、
`legal_move_count`、`terminal_reason` 和 `winner`；仅当没有合法着法时，`terminal_reason` 为
`checkmate`（将死）或 `stalemate`（象棋困毙，同样判负）。此时 `best_move=null`、`score=null`，
`display_text` 明确说明胜方，`analysis_status=terminal`；它不是引擎故障。正常搜索为
`analysis_status=completed`。`/v1/analyses` 的底层 `status` 相应为 `terminal` 或 `completed`。

非行棋方的将帅已被将军时，FEN 解题接口返回 `422 SIDE_TO_MOVE_CONFLICT`。这表示行棋方与
局面不一致，也可能源于错识棋子，不等于棋局已结束；系统不自动交换行棋方。

## `POST /v1/solve`

参数是在 `/v1/recognitions` 基础上增加 `movetime_ms` 和 `max_candidates`。服务先执行真实视觉识别；只有结果为
`accepted` 且行棋方已知时，才把 `full_fen` 送入引擎。响应同时包含：

| 表单字段 | 默认值 | 含义 |
|---|---|---|
| `image` | 必填 | 原始棋盘图文件 |
| `side_to_move` | `auto` | 原图下方为我方；也可指定 `red`/`black` |
| `orientation` | `auto` | 棋盘方向 |
| `movetime_ms` | `3000` | 首选预算；实际单招≤9000、双招≤8000 |
| `max_candidates` | `auto`（等效 1） | 只算首选；填 `2` 才核验备选≤1000 ms |
| `pc` | `cloud` | `cloud` 由服务器计算；获授权的调用者可以指定已配置的 `PC1` 等主机 |

这些字段不包括鉴权所用的 HTTP 头。省略 `pc` 即使用原有服务器计算。指定个人主机时，
服务器仍负责识图与返回结果，只将完整 FEN 和搜索参数发给该主机。成功的解题响应通过
`X-RakuXQ-Compute-Target` 标明执行位置；主机离线或超时时保留识图结果，并返回对应错误。
不提供 `max_depth` 或 `mode/pro`；已知局面接口 `/v1/solutions` 使用 JSON 的 `time_ms`，不是 `movetime_ms`。

- `fen`：快捷指令已经使用的简化 FEN；
- `recognition`：完整、可审计的原识别结果；
- `analysis`：最佳着法、红方视角整数评分、PV 和可复现引擎信息。

所有已完成识别的融合响应均提供顶层 `display_text` 和独立 `analysis_status`。快捷指令可以直接
显示 `display_text`；仅当 `status=accepted` 且 `analysis_status=completed` 时执行推荐着法。

| 情况 | HTTP | 顶层 `status` | `analysis_status` | `analysis` |
|---|---|---|---|---|
| 识别通过且正常出招 | 200 | `accepted` | `completed` | 着法、评分等 |
| 识别通过且确认终局 | 200 | `accepted` | `terminal` | 终局状态，`best_move=null` |
| 视觉需要复核/拒识 | 200 | 原识别状态 | `not_started` | `null` |
| 识别通过但行棋方/局面冲突 | 200 | `review_required` | `invalid_position` | `null` |
| 识别通过但引擎不可用/超时/失败 | 200 | `partial_success` | `failed` | `null` |

后两种情况保留原 `fen` 和完整 `recognition`（其中 `status` 仍为 `accepted`），并返回
`error: {code, message, http_status}`；`http_status` 记录分析阶段原来的 422/502/503/504，
融合响应本身为 200。`code` 分别为 `SIDE_TO_MOVE_CONFLICT`、`INVALID_XIANGQI_FEN`、
`ENGINE_NOT_CONFIGURED`、`ENGINE_TIMEOUT` 或 `ENGINE_ANALYSIS_FAILED`。不能把 HTTP 200
单独视为解题成功，也不能把保留的 FEN 当作已通过引擎合法性验证。

`auto` 继续按原图下方确定我方；行棋方冲突时提示核对当前轮次和棋子位置，不自动换边。
鉴权/引擎权限、图片输入、搜索预算错误仍使用原非 2xx 响应；无个人引擎权限返回
`403 ENGINE_ACCESS_DENIED`。单独的 FEN 解题接口保留原 422/502/503/504 HTTP 错误契约。

## 官方托管短期审计

为评估早期准确率、稳定性和失败模式，官方托管服务对**有效 API Key** 的调用保存原始上传文件、
表单参数、完整响应、HTTP 状态、耗时、请求 ID 和 Key ID。明文 Key 不记录；无效、过期、吊销或
缺少 Key 的请求不保存请求体。每条记录最长保存 12 小时，达到 2 GiB 容量上限时会更早删除最旧
记录。短期审计不构成永久数据集或训练授权，也不会进入 Git。
