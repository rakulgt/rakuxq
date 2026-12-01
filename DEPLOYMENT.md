# RakuXQ 生产部署

## 已登记拓扑

- 正式域名：`xq.rakubank.com`
- 免费 VPN/境外出口加速域名：`xq-fast.rakubank.com`（Cloudflare 橙云）
- 服务器：`raku-cn-prod-01` (`1.117.71.5`)
- 部署根：`/opt/raku/portable/rakuxq`
- 版本目录：`/opt/raku/portable/rakuxq/releases/<git-revision>`
- 当前版本：`/opt/raku/portable/rakuxq/current`
- systemd：`rakuxq-api.service`
- 回环端口：`127.0.0.1:8040`
- 公网入口：`https://xq.rakubank.com/v1/recognitions`
- FEN 远程解题入口：`https://xq.rakubank.com/v1/solutions`（当前仍仅允许维护者个人 Key；与免费 Lab 分离）
- 棋局实验室：`https://xq.rakubank.com/lab`
- 免费 Lab 引擎入口：`POST /api/lab/analyses`（仅同源网页、免 Key、默认单招 3 秒，搜索预算最多 9 秒）
- 标准 FEN 入口：`https://xq.rakubank.com/fen/<standard-fen>`
- 健康检查：`https://xq.rakubank.com/healthz`
- 密钥库：`/opt/raku/secrets/rakuxq/api-keys.sqlite3`
- 临时 Key 来源指纹秘密：`/opt/raku/secrets/rakuxq/trial-key-pepper`
- 运行日志：journald 单元 `rakuxq-api`
- Nginx 日志：`/opt/raku/logs/rakuxq/`
- 匿名统计库：`/opt/raku/logs/rakuxq/public-metrics/public-metrics.sqlite3`
- 城市定位库：`/opt/raku/portable/rakuxq/geoip/dbip-city-lite.mmdb`
- 备份：`/opt/raku/backups/rakuxq/`

已鉴权调用的上传原图和完整交互记录短期保存在
`/opt/raku/logs/rakuxq/interactions/`，用于早期准确率和稳定性分析。每条记录含原图、请求参数、
完整响应、状态码、耗时和 Key ID，不含明文 API Key；12 小时后由
`rakuxq-audit-retention.timer` 自动删除，磁盘占用达到 2 GiB 时优先删除最旧记录。记录不会进入
Git、永久样本集或自动训练集。模型只读保存在 `/opt/raku/portable/rakuxq/models/`，来源与校验
信息见 `models/manifest.json`。

匿名统计库跨版本保留：单条事件最多保留 720 小时且总量最多 100,000 条，任一上限触发时删除
最旧明细；`public_totals` 只保存累计数字。该目录由 `rakuxq` 专用用户以 `0700` 访问，不得随发布
清空。官网根路径、`/api/public/stats` 和游标分页的 `/api/public/events` 无需 API Key，但公开响应
不得出现客户、请求标识或原始 IP。`rakuxq-metrics-backup.timer` 每天使用 SQLite 在线备份创建
一致性快照，保存到 `/opt/raku/backups/rakuxq/metrics/` 并自动删除超过 30 天的旧快照；
`rakuxq-metrics-retention.timer` 每小时独立执行一次双重上限清理，因此即使没有新请求或官网访问，
过期明细也不会无限滞留。

包含推荐招法字段的升级会为 `public_events` 增加可空 `recommended_move TEXT`，并从短期审计
成功响应按原记录与相同 FEN 补齐已有答案，不增加累计计数。发布前使用 SQLite 在线备份保存
匿名统计库；这是向后兼容的增量迁移，回滚旧应用时可以保留该列，不删除或重建数据库。

部署脚本从 DB-IP 官方 HTTPS 地址独立下载月度 City Lite MMDB，并在本地解析请求 IP。统计库只写入
近似国家代码与名称，不写入地区、城市或坐标；原始 IP 不落库，也不会发送给在线定位服务。City Lite 使用
CC BY 4.0，官网必须保留 `IP Geolocation by DB-IP` 链接；数据库过期超过 32 天时，后续部署会尝试
更新，下载失败且已有可读数据库时保留旧版，首次安装失败则中止发布。

与定位无关的紧急修复可显式使用 `scripts/deploy.ps1 -KeepExistingGeoIP`，避免月度大文件
下载延误业务修复。该选项只保留已有、可被 MMDB 解析器验证的数据库；不存在或损坏即中止，
不声称数据已更新。默认行为仍为过期刷新。

## 法律正文与最小确认凭据

官网 `/terms`、`/privacy` 使用随版本打包的不可变 UTF-8 正文；`/legal/versions` 提供归档。版本、正文摘要和实际发布日期必须一致，已发布正文不得原地改写。协议运营主体及通讯资料只维护在正式正文，不在部署日志复制。

独立凭据库为 `/opt/raku/logs/rakuxq/legal/acceptances.sqlite3`，目录权限 0700、文件 0600；systemd 通过非秘密 `RAKUXQ_LEGAL_CONSENTS_DB` 指向它。只记录随机凭据摘要、可选 Key 内部标识摘要、版本、正文摘要及时间，不保存原图、FEN、原始 IP 或明文 Key，不进入 Git，不随版本清空。

`rakuxq-legal-retention.timer` 每分钟独立清理自确认日起已满三年的记录；普通浏览不重置期限。`/api/legal/` 受同源校验、小请求体限制与既有网页入口限流保护。训练采集仍为关闭；本次没有建立或启用长期训练库。

部署必须保留既有 `api.env` 和密钥库，不因默认模板覆盖当前搜索预算或引擎权限。除健康版本外，验收 `/terms`、`/privacy`、归档正文和 `/api/legal/status`，确认凭据库可用且训练开关为 false；回滚旧版本时保留独立凭据库，并恢复备份中的本项目 Nginx/systemd 配置。

## 首次与后续发布

本地必须使用已验证的 ONNX 权重、干净的 Git 工作区和已登记 SSH 别名：

```powershell
pwsh -NoProfile -File scripts/deploy.ps1
```

该入口会校验模型，通过 `git archive` 生成可追溯版本，在新版本目录安装 Python venv，校验
Nginx，原子切换 `current` 并执行回环健康检查。正式密钥库已存在时绝不会被本地副本覆盖。

首次 DNS 接入后执行 Certbot 签发；之后由已有 Certbot 自动续期机制管理。发布脚本检测到
`/etc/letsencrypt/live/xq.rakubank.com/` 后会自动安装 TLS 版 Nginx 配置，不会在后续发布中
覆盖或丢失源站 HTTPS。

Apple 快捷指令公开分享地址通过服务器环境变量 `RAKUXQ_SHORTCUT_URL` 设置，只允许
`https://www.icloud.com/shortcuts/...`；未设置时官网显示“即将开放”。分享的快捷指令不得包含 Key。

公开开发文档位于 `/developers`。`POST /api/public/trial-keys` 签发 6 分钟测试 Key；部署脚本首次
发布时生成独立 pepper 文件，后续发布保留原值且不输出内容。临时签发使用 HMAC 来源指纹、同一
来源单活、最多 100 个全局活跃 Key 和 Nginx IP 突发限流。该入口不得写入 access log 的请求体或
返回明文 Key；响应必须禁止缓存。

`xq.rakubank.com` 当前使用 Cloudflare **仅 DNS（灰云）**，直接解析到已登记源站，以避免中国大陆
客户端上传图片时绕行境外 Cloudflare 节点。客户端直接使用源站 Let's Encrypt 证书建立 HTTPS；
Cloudflare 的 SSL/TLS 模式在仅 DNS 状态下不参与本域名传输。切回代理模式前必须重新进行上传延迟、
真实客户端 IP、限流和 HTTPS 验收。

`xq-fast.rakubank.com` 是零成本加速入口，不替代正式域名。它使用 Cloudflare 免费橙云与 Universal
SSL；一级子域名结构确保免费边缘证书能够覆盖。两个入口共享应用、鉴权、限流和数据策略；响应头
`X-RakuXQ-Ingress` 与匿名 Nginx 时序日志中的 `host` 用于区分路线。Apple 快捷指令在手机 VPN
开启或直连上传异常时使用该入口，普通中国大陆网络仍可使用 `xq.rakubank.com`。旧的多层域名
`vpn.xq.rakubank.com` 不受免费 Universal SSL 默认覆盖，已从 Nginx 与源站续期证书移除；其 DNS
记录可以安全删除。

TLS 入口启用 HTTP/2；Let's Encrypt 公共选项提供会话缓存与 TLS 1.2/1.3。图片接口响应通过
`Server-Timing` 披露请求接收和应用处理耗时。项目 access log 使用不含 IP、Key、查询参数和
User-Agent 的专用格式，只记录方法、路径、状态、请求/响应字节数以及 Nginx/上游分段耗时，
并继续按小时轮转 48 份。

## API Key 运营

可选次数额度与签发命令见 [Key 次数契约](docs/api-keys.md)。升级前必须 SQLite 在线备份
密钥库并备份本项目环境文件；新版本启动仅增量建表，不重建或修改旧 Key。回滚到不支持
次数的旧程序前，先吊销本次新建的次数 Key，再恢复应用与引擎白名单环境；禁止用旧备份
覆盖仍在使用的密钥库。个人次数卡另需显式加入维护者白名单，额度不会自动赋予出招权限。

服务端只保存 Key 的 SHA-256 哈希。签发时明文只显示一次：

```bash
/opt/raku/portable/rakuxq/current/.venv/bin/python -m rakuxq_api.key_cli \
  --database /opt/raku/secrets/rakuxq/api-keys.sqlite3 \
  create --label "customer-name" --days 365
```

查看非敏感元数据、续期和吊销：

```bash
python -m rakuxq_api.key_cli --database /opt/raku/secrets/rakuxq/api-keys.sqlite3 list
python -m rakuxq_api.key_cli --database /opt/raku/secrets/rakuxq/api-keys.sqlite3 renew --id <key-id> --days 365
python -m rakuxq_api.key_cli --database /opt/raku/secrets/rakuxq/api-keys.sqlite3 revoke --id <key-id>
```

RakuXQ Lab 网站内使用永久免费且无需 Key。`39 元人民币/年`只适用于当前图片识别等远程 API 托管 Key，续费联系微信 `lgtqcn`；未来远程引擎 API 若商业开放，必须另行明确授权与定价。收款后使用 `renew` 延长原 Key；只有泄露或主动更换时才重新签发。

## 独立引擎基线升级

Pikafish 程序与 NNUE 不进入应用发布目录或 Git。升级时先在
`.github/workflows/build-pikafish-master.yml` 固定上游提交并使用 Rocky Linux 9 构建，再通过
`scripts/install-pikafish-master-server.sh` 安装到独立候选目录。用
`scripts/benchmark-pikafish.py` 对新旧引擎串行运行同一组局面并确认 UCI、合法着法、评分、PV
和资源占用后，才运行 `scripts/activate-pikafish-master-server.sh` 原子更新引擎环境变量。激活脚本
会备份旧环境、等待健康端点返回目标提交；失败自动恢复旧环境并重启服务。小型生产主机禁止直接
并行编译引擎，程序提交与 NNUE 哈希必须成对记录在 `engines/manifest.json`。

## 容量与安全边界

- 单 Uvicorn worker，ONNX Runtime 两线程，避免在 4 核 3.6 GiB 主机上与其他产品抢占资源。
- 视觉在单容量后台线程通道内执行，不阻塞 ASGI 事件循环。`RAKUXQ_ENGINE_WORKERS`
  为仅服务端配置，默认 1、上限 2；每进程继续使用 `RAKUXQ_ENGINE_THREADS` 和
  `RAKUXQ_ENGINE_HASH_MB`，所以加通道也会增加 CPU/内存消耗。启用 2 前应验证同预算
  并发、常驻内存和当前主机余量，备份 api.env；无资源余量时恢复为 1 并仅重启本 API。
  两阶段搜索始终租用同一进程，空闲时优先复用最近进程的 Hash，不缓存旧图或旧答案。
- systemd `MemoryMax=1200M`；Nginx 限制单请求约 13 MiB、每 Key 每分钟 30 次、突发 10 次、并发 2 次。
- `/healthz` 不要求 API Key；`/v1/recognitions` 和 `/v1/fen` 必须鉴权。
- `/v1/solutions`、`/v1/analyses` 和 `/v1/solve` 除有效 Key 外还必须命中
  `RAKUXQ_ENGINE_ALLOWED_KEY_IDS`；其他 Key 返回 `403 ENGINE_ACCESS_DENIED`。引擎未配置时明确返回
  `503 ENGINE_NOT_CONFIGURED`。
- `/api/lab/analyses` 只服务 RakuXQ Lab：不要求 Key，但必须通过同源 `Origin`/Fetch Metadata 校验，Nginx 按 IP 限制每分钟 60 次、突发 8 次和并发 1 次；默认单招 3000 毫秒，上限 9000。明确选择两招时首选最多 8000、备选最多另用 1000，总搜索预算最多 9000；上游读取超时为 45 秒以容纳搜索和排队，不是增加搜索预算。它不进入 OpenAPI，也不替代 `/v1/*` 远程接口。
- `/`、`/api/public/stats` 与 `/api/public/events` 公开访问，只提供官网资源和匿名指标。
- `/developers` 与 `/api/public/trial-keys` 公开访问；后者只签发 6 分钟、不可续期的测试 Key。
- API Key 和密钥库不得进入 Git、聊天、普通日志或部署记录。
- 短期审计只保存有效 Key 的调用；匿名、无效、过期或吊销 Key 的请求不保存请求体。
- `rakuxq-audit-retention.timer` 每分钟清理一次过期审计，并触发项目访问日志的小时级轮转；
  原图和交互目录保留上限为 12 小时。

常规 A 发布会保留备份主配置中已经存在的 B 路由 include，但不启动或续期 B；不得把
保留入口误认为重新授权试验。`scripts/benchmark-runtime.py` 可用安装好的同一引擎和权重
对比一次或两次并发，原图只能在服务器内按已有诊断授权使用，输出仅保留耗时和语义摘要。

## 私人出招主机

`POST /v1/solve` 默认由当前服务器识图和出招。向已有引擎权限的调用者开放个人主机时，
将 `RAKUXQ_PC_TARGETS_FILE` 指向服务账户可读的私有 JSON 文件。配置中的 `port` 是服务器本机
的 SSH 反向转发端口，`caller_key_ids` 是有权使用这台主机的云端 Key ID，`api_key` 是出招主机的引擎凭据。

```json
{
  "PC1": {
    "port": 18042,
    "caller_key_ids": ["key_id_for_the_authorized_caller"],
    "api_key": "pc_engine_api_key"
  }
}
```

个人主机复用仅监听回环地址的 RakuXQ `/v1/analyses`。为隧道使用专用 SSH 凭据和账户，
只允许在服务器回环地址上监听登记端口。以下为本机引擎监听 `8042` 时的示例。

```powershell
ssh -NT -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=3 `
  -R 127.0.0.1:18042:127.0.0.1:8042 pc-ssh-alias
```

验收时，用有权限的调用 Key 对同一张测试图分别省略 `pc` 和传 `pc=PC1`，核对实际执行位置
与完整识图结果。另测普通 Key 的拒绝响应，以及隧道断开时 `PC_OFFLINE` 和 FEN 保留行为。

## 回滚

发布失败时脚本会尽量将 `current` 恢复到原版本。手工回滚时，把 `current` 软链接指向上一个
`releases/<git-revision>`，重启 `rakuxq-api.service`，再验证回环与公网健康检查。Nginx 和 systemd 配置的变更前副本位于
`/opt/raku/backups/rakuxq/<timestamp>-<revision>/`。

## 明确授权的私人 B 测试（48 小时）

B 不走 A 的 `current` 激活流程。临时运行源码位于 `b-trials/<git-revision>/source`，
Python/API 运行时固定引用部署时 A 的已安装 release；单独的 `rakuxq-b.service` 只监听
`127.0.0.1:8041`，一个 worker、一个引擎线程、ORT 单线程、16 MiB Hash、CPUQuota 100%、
MemoryMax 640 MiB，低优先级；在途请求超过一个时返回 429，不给 A 引擎增加队列。

公网 URL 仅增加 `/b`：两个既有域名均可使用 `/b/v1/solve`、`/b/v1/solutions` 及另三个
现有 v1 路径；参数、主要 JSON 和认证头不变。健康检查为 `/b/healthz`。
B 始终要求有效 Key 和既有维护者引擎白名单，包括 B 的纯识图入口；不开放免费 Lab、领取 Key
或其他管理路径。响应带 `X-RakuXQ-Plan: B-experimental` 和固定 UTC 截止头，禁止缓存。
识图暂复用 A 的同一组权重，出招只用固定摘要的自有程序及自有启动网络，不回退到 Pikafish。

安装入口是本组件 `tools/deploy_b_server.py`，只在服务器新建的规范 `b-trials/<revision>/source`
中运行，要求完整 Git revision、自有候选/网络路径及摘要。它备份本项目 Nginx 后，仅增加 B
路由、独立限流区和独立 systemd 单元，通过语法/健康后平滑 reload；失败回滚 B 配置，不重启 A。
禁止把已存在的 B 配置当成可覆盖的临时文件；延长窗口需要新的用户授权。

固定 UTC 到期记录在受控试验目录 `trial.json` / `trial.env`：ASGI 每次调用检查，重启不能续期；
独立的 `rakuxq-b-expire.timer` 以绝对日历时间停止并禁用 B，另有 RuntimeMaxSec 兜底。
到期且进程仍在时返回 410；停止后入口返回 503 / `B_TEST_OFFLINE`，不会转发给 A。

B 审计独立位于 `/opt/raku/logs/rakuxq/b-interactions`，最多 12 小时、容量最多 256 MiB；
`rakuxq-b-audit-retention.timer` 每分钟清理，测试关闭后仍继续清理最后上传的图片。
不写入 A 的匿名统计、不启用训练采集，不创建或修改客户 Key。日志只用现有脱敏格式。

手动提前关闭只需 `systemctl disable --now rakuxq-b.service`；保留审计清理任务。
需要撤销路由时按对应部署记录恢复本项目 Nginx 备份并 `nginx -t` / reload，不改 A 的 current。


## 内部只读运营汇总导出

独立 ops-export-releases/<release>/ 与 ops-export-current，不切换 A 或 B 的源码、引擎、模型及服务。rakuxq-ops-summary.timer 每分钟以 rakuxq 用户只读打开既有 public-metrics SQLite，仅导出计数、状态与耗时白名单到 exports/ops-summary/summary.json。目录 setgid 2750、文件 0640，只授予内部读取组；无原图、FEN、Key、用户标识和原始事件。

安装前验证脚本与现有表结构、源库可读及输出目录权限，保存前一链接与自有 unit，再安装独立 timer/service；重发只切换本适配器并重启此 oneshot，不使用主 API 发布入口。输出超过五分钟无更新时消费者标记不可用。故障停用本导出 timer，恢复其前一链接/unit；保留源库和原 API，不恢复覆盖任何业务数据。具体初次安装记录见 docs/deployments/20261101-ops-summary.md。

项目统计 manifest 保持 configured：没有网页 PV/UV、全请求分母、独立测试过滤和完整行为路径，不宣称整体接入 verified。独立仓库的协议及只含本项目域名的策略快照见 docs/governance；`node docs/governance/check-project-analytics.mjs --preflight` 只查配置，严格交付检查目前应失败。
