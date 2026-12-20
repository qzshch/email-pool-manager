import { compile } from "html-to-text";
import PostalMime, { decodeWords } from "postal-mime";

const PREVIEW_LENGTH = 500;
const PREVIEW_HTML_LIMIT = 65_536;

const htmlToText = compile({
  wordwrap: false,
  selectors: [
    { selector: "a", options: { ignoreHref: true } },
    { selector: "img", format: "skip" },
  ],
});

function readableText(text, html) {
  return text?.trim() || !html ? text : htmlToText(html);
}

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Headers": "Authorization, Content-Type",
      "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
    },
  });
}

function authorized(request, env) {
  if (!env.EMAIL_POOL_TOKEN) return false;
  const header = request.headers.get("Authorization") || "";
  const token = header.replace(/^Bearer\s+/i, "").trim();
  return token === env.EMAIL_POOL_TOKEN;
}

async function notifyMail(env, payload) {
  // 实时事件推送（Durable Object）失败不影响收信落库
  try {
    const id = env.MAIL_EVENTS.idFromName("email-pool");
    const stub = env.MAIL_EVENTS.get(id);
    await stub.fetch("https://mail-events/notify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  } catch (e) {
    // ignore
  }
}

// Durable Object：保存后端（邮箱池服务）的 WebSocket 长连接并转发新邮件事件
export class MailEvents {
  constructor(ctx, env) {
    this.ctx = ctx;
    this.env = env;
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (request.headers.get("Upgrade") === "websocket") {
      const pair = new WebSocketPair();
      const client = pair[0];
      const server = pair[1];
      this.ctx.acceptWebSocket(server);
      return new Response(null, { status: 101, webSocket: client });
    }
    if (request.method === "POST" && url.pathname === "/notify") {
      let payload = "";
      try {
        payload = await request.text();
      } catch {}
      let delivered = 0;
      if (payload) {
        for (const ws of this.ctx.getWebSockets()) {
          try {
            ws.send(payload);
            delivered += 1;
          } catch (e) {
            try {
              ws.close(1011, "send failed");
            } catch {}
          }
        }
      }
      return json({ ok: true, delivered });
    }
    return json({ ok: false, error: "not found" }, 404);
  }

  async webSocketMessage(ws, message) {}
  async webSocketClose(ws, code, reason, wasClean) {}
  async webSocketError(ws, error) {}
}

export default {
  // Email Routing catch-all -> this Worker
  async email(message, env, ctx) {
    const to = String(message.to || "").toLowerCase().trim();
    const from = String(message.from || "");
    const subject = message.headers.get("subject") || "";
    let text = "";
    let html = "";
    try {
      const buffer = await new Response(message.raw).arrayBuffer();
      const parsed = await PostalMime.parse(buffer);
      text = parsed.text || "";
      html = typeof parsed.html === "string" ? parsed.html : "";
    } catch (e) {
      text = "[parse error] " + (e && e.message ? e.message : String(e));
    }
    const receivedAt = new Date().toISOString();
    await env.DB.prepare(
      "INSERT INTO messages (address, sender, subject, text, html, received_at) VALUES (?, ?, ?, ?, ?, ?)"
    )
      .bind(to, from, subject, text, html, receivedAt)
      .run();
    await notifyMail(env, {
      type: "mail",
      address: to,
      sender: from,
      subject: decodeWords(subject || ""),
      received_at: receivedAt,
    });
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;

    if (request.method === "OPTIONS") return json({ ok: true });
    if (path === "/health") return json({ ok: true });

    if (!authorized(request, env)) {
      return json({ ok: false, error: "unauthorized" }, 401);
    }

    // GET /v1/events（WebSocket）→ Durable Object；后端邮箱池服务保持一条长连接接收新邮件事件
    if (path === "/v1/events") {
      if (request.headers.get("Upgrade") !== "websocket") {
        return json({ ok: false, error: "websocket required" }, 426);
      }
      const id = env.MAIL_EVENTS.idFromName("email-pool");
      return env.MAIL_EVENTS.get(id).fetch(request);
    }

    // POST /v1/events/test（鉴权后）调试：向事件通道广播一条 mail 事件
    if (request.method === "POST" && path === "/v1/events/test") {
      let body = {};
      try {
        body = await request.json();
      } catch {}
      const address = String(body.address || "").toLowerCase().trim();
      if (!address) return json({ ok: false, error: "address required" }, 400);
      const payload = {
        type: "mail",
        address,
        sender: String(body.sender || "test@local"),
        subject: String(body.subject || "test"),
        received_at: String(body.received_at || new Date().toISOString()),
      };
      const id = env.MAIL_EVENTS.idFromName("email-pool");
      const res = await env.MAIL_EVENTS.get(id).fetch("https://mail-events/notify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      return json({ ok: true, sent: payload, do_status: res.status });
    }

    // POST /v1/addresses  {address}
    if (request.method === "POST" && path === "/v1/addresses") {
      let body = {};
      try {
        body = await request.json();
      } catch {}
      const address = String(body.address || "").toLowerCase().trim();
      if (!address || !address.includes("@")) {
        return json({ ok: false, error: "invalid address" }, 400);
      }
      await env.DB.prepare(
        "INSERT INTO addresses (address, created_at) VALUES (?, ?) ON CONFLICT(address) DO NOTHING"
      )
        .bind(address, new Date().toISOString())
        .run();
      return json({ ok: true, address });
    }

    // GET /v1/addresses
    if (request.method === "GET" && path === "/v1/addresses") {
      const { results } = await env.DB.prepare(
        "SELECT address, created_at FROM addresses ORDER BY created_at DESC LIMIT 1000"
      ).all();
      return json({ ok: true, items: results || [] });
    }

    // GET /v1/messages?address=...&limit=
    if (request.method === "GET" && path === "/v1/messages") {
      const address = (url.searchParams.get("address") || "").toLowerCase().trim();
      const limit = Math.min(Math.max(parseInt(url.searchParams.get("limit") || "20", 10) || 20, 1), 100);
      const columns = `
        id, address, sender, subject, received_at,
        substr(coalesce(text, ''), 1, ${PREVIEW_LENGTH}) AS preview,
        CASE WHEN trim(coalesce(text, ''), char(9, 10, 13, 32)) = ''
          THEN substr(html, 1, ${PREVIEW_HTML_LIMIT})
        END AS preview_html`;
      const stmt = address
        ? env.DB.prepare(
            `SELECT ${columns} FROM messages WHERE address = ? ORDER BY id DESC LIMIT ?`
          ).bind(address, limit)
        : env.DB.prepare(`SELECT ${columns} FROM messages ORDER BY id DESC LIMIT ?`).bind(limit);
      const { results } = await stmt.all();
      const items = (results || []).map(({ preview_html, ...message }) => ({
        ...message,
        subject: decodeWords(message.subject || ""),
        preview: readableText(message.preview, preview_html).slice(0, PREVIEW_LENGTH),
      }));
      return json({ ok: true, items });
    }

    const byId = path.match(/^\/v1\/messages\/(\d+)$/);
    if (byId && request.method === "GET") {
      const row = await env.DB.prepare("SELECT * FROM messages WHERE id = ?")
        .bind(Number(byId[1]))
        .first();
      if (!row) return json({ ok: false, error: "not found" }, 404);
      return json({
        ok: true,
        item: {
          ...row,
          subject: decodeWords(row.subject || ""),
          text: readableText(row.text, row.html),
        },
      });
    }

    if (byId && request.method === "DELETE") {
      await env.DB.prepare("DELETE FROM messages WHERE id = ?").bind(Number(byId[1])).run();
      return json({ ok: true });
    }

    return json({ ok: false, error: "not found" }, 404);
  },
};
