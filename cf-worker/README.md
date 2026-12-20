# email-pool-worker（Cloudflare Email Worker）

corekiln.com 收信基础设施：Email Routing catch-all → 本 Worker → 解析 MIME 存 D1 → Bearer API 读取。
email-pool-manager 的 `corekiln` provider 通过该 API 建地址、查信、取验证码。

> 依赖：`postal-mime`（MIME 解析 + `decodeWords`）与 `html-to-text`（HTML-only 邮件转纯文本预览）。

## 部署（zone 已迁移到 Cloudflare 后）

```bash
cd cf-worker
npm install                      # postal-mime + html-to-text
npx wrangler login               # 或 CLOUDFLARE_API_TOKEN 环境变量
npx wrangler d1 create email-pool          # 首次/换库才需要；本仓库 wrangler.toml 已回填 database_id
npx wrangler d1 execute email-pool --remote --file schema.sql
npx wrangler secret put EMAIL_POOL_TOKEN   # 自定义一串强随机 token
npx wrangler deploy
```

路由（避免 workers.dev 在国内访问不稳，走自有域名）：

- Cloudflare Dashboard → Workers → email-pool-worker → Settings → Triggers → Add route：
  `email-api.corekiln.com/*`（zone: corekiln.com）
- DNS 添加占位记录（Proxied）：`AAAA email-api → 100::`（或 A → 192.0.2.1）

## Email Routing

Dashboard → Email → Email Routing → Enable（自动写入 MX 与 SPF）→ Catch-all → Send to Worker → `email-pool-worker`。
`support@corekiln.com` 如需继续转发：添加一条自定义地址规则（优先级高于 catch-all）。

## API

鉴权：`Authorization: Bearer $EMAIL_POOL_TOKEN`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 免鉴权健康检查 |
| POST | `/v1/addresses` `{address}` | 登记地址（catch-all 本身已收；登记用于管理） |
| GET | `/v1/addresses` | 地址列表 |
| GET | `/v1/messages?address=a@corekiln.com&limit=20` | 按地址列最新邮件（含 500 字预览） |
| GET | `/v1/messages/{id}` | 邮件全文（text/html） |
| DELETE | `/v1/messages/{id}` | 删除邮件 |

## 邮件内容解码（读取时）

- **MIME 主题解码**：`/v1/messages` 列表与 `/v1/messages/{id}` 返回时用 `postal-mime` 的 `decodeWords()` 解码 `subject`（如 `=?utf-8?b?...?=` → 中文）。
- **HTML-only 邮件预览**：当 `text` 为空而 `html` 非空时，列表 SQL 额外取 `preview_html`（`html` 前 64KB），用 `html-to-text`（`wordwrap:false`、跳过图片、链接不附 URL）转纯文本作为 `preview`（截 500 字）；详情接口的 `text` 也做同样回退。
- 解码在读取时动态进行，历史邮件无需迁移；D1 仍保留原始 `subject`/`html`。

## 实时事件（WebSocket → Durable Object）

- Worker 导出 Durable Object `MailEvents`；`GET /v1/events`（Bearer 鉴权，WebSocket Upgrade）由后端邮箱池服务保持**一条**常驻连接。
- 新邮件落 D1 后，`notifyMail()` 把 `{type:"mail", address, sender, subject, received_at}` 推给 DO，DO 广播给已连接后端；后端更新 `last_message_at` 并经 `/api/ws/emails` 推给浏览器（前端无轮询）。
- 断线重连后后端只做一次 `GET /v1/messages?limit=100` 补查，不做周期轮询。
- 调试：`POST /v1/events/test`（Bearer 鉴权）可广播一条测试 mail 事件，如 `{"address":"a@corekiln.com","received_at":"2026-12-20T14:00:00Z"}`（仅写入事件，不改 D1）。
- `wrangler.toml` 已包含 `MAIL_EVENTS` DO binding 与 `v1` migration（`new_sqlite_classes`）；`wrangler deploy` 即生效。`EMAIL_POOL_TOKEN` secret 需与后端 `corekiln_api_token` 一致。
- ⚠️ 部署前先核对线上版本（`wrangler deployments list` / Cloudflare Dashboard 版本历史），确认不会覆盖只存在于线上或本地未提交的改动（2026-12-20 曾误覆盖 MIME 解码改动，已合并回本仓库）。
