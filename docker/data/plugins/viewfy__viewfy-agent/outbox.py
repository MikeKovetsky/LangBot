"""Poll Viewfy diegetic outbox → LangBot personality rewrite → send via LangBot."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from main import ViewfyAgentPlugin

log = logging.getLogger("viewfy_agent.outbox")

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_UNTIL_CLOSE = re.compile(r"^.*?</think>", re.DOTALL | re.IGNORECASE)

POLL_SEC = 20
DELIVER_RETRIES = 2  # attempts after the first (= 3 total)
DELIVER_RETRY_SEC = 3.0

# Telegram reports "group chat was deleted" even when the chat still exists
# and getChatMember is `left` / `kicked`. Do not DM-fallback those.
_GROUP_GONE = (
    "group chat was deleted",
    "bot was kicked",
    "bot is not a member",
    "chat not found",
)


class GroupGone(RuntimeError):
    """Bot cannot send to this group; pin should be dropped."""


# Telegram's answers when the message we want to edit is no longer there.
_EDIT_GONE = ("message to edit not found", "message can't be edited", "message_id_invalid")


async def _send_formatted(
    plugin: ViewfyAgentPlugin,
    chat_id: str,
    body_text: str,
    markup: dict[str, Any] | None,
    *,
    edit_of: dict[str, Any] | None = None,
    link: tuple[str, str] | None = None,
) -> int | None:
    """MarkdownV2 (markdown_card) → HTML → plain. Always the same chat.

    Returns the Telegram message id, or None when nothing went out. With
    `edit_of` the existing card is rewritten in place; a card the founder
    deleted falls back to a fresh send. `link` (label, url) is one text link
    under the body, kept whole whatever the body's length.
    """
    import cta

    md, htm, plain = cta.link_lines(*link) if link else ("", "", "")
    attempts: list[tuple[str | None, str]] = [
        ("MarkdownV2", cta.markdownv2_from_markdownish(body_text)[: 4000 - len(md)] + md),
        ("HTML", cta.html_from_markdownish(body_text)[: 4000 - len(htm)] + htm),
        (None, body_text[: 4000 - len(plain)] + plain),
    ]
    method = "editMessageText" if edit_of else "sendMessage"
    last_desc: str | None = None
    for parse_mode, payload in attempts:
        body: dict[str, Any] = {
            "chat_id": chat_id,
            "text": payload,
            "disable_web_page_preview": True,
            "link_preview_options": {"is_disabled": True},
        }
        if edit_of:
            body["message_id"] = edit_of.get("message_id")
        if parse_mode:
            body["parse_mode"] = parse_mode
        if markup:
            body["reply_markup"] = markup
        out = await plugin._tg(method, body)
        if out.get("ok"):
            result = out.get("result") if isinstance(out.get("result"), dict) else {}
            mid = result.get("message_id", edit_of.get("message_id") if edit_of else None)
            return int(mid) if mid is not None else None
        last_desc = str(out.get("description") or "")
        low = last_desc.lower()
        if edit_of and "message is not modified" in low:
            return int(edit_of.get("message_id"))
        if edit_of and any(s in low for s in _EDIT_GONE):
            log.info("outbox card %s gone from chat %s, sending fresh", edit_of.get("message_id"), chat_id)
            return await _send_formatted(plugin, chat_id, body_text, markup, link=link)
        log.warning("outbox %s %s failed: %s", method, parse_mode or "plain", last_desc)
        if _group_gone(chat_id, last_desc):
            raise GroupGone(last_desc or "bot left group")
    return None


def _group_gone(chat_id: str, description: str | None) -> bool:
    if not str(chat_id).startswith("-"):
        return False
    hay = (description or "").lower()
    return any(s in hay for s in _GROUP_GONE)

# The persona and the report's opening and close come from voice.py, per reader.
REWRITE_RULES = """You are rewriting an INTERNAL event into a chat update for the reader.
Rules:
- First line is what happened. No preamble. No "Great news!".
- Diegetic only: never show UUIDs, internal ids, status enums, action_id, or JSON keys.
- Talk in product names, domains, and channel names (HN, Reddit, etc.).
- Do NOT include the draft body. Do NOT invent draft text. Framing only.
- Do NOT invent numbers. Only report counts present in facts_json. Omit zero/missing sections.
- If needs_approval is true (and kind is not daily_digest), say a draft is ready. Do not say
  "reply approve or reject" (Queue it / Skip buttons are attached). Never imply the bot
  posts it: queueing hands the reply to the reader (extension) or the operator to post.
- If rung_phrase is present, say what the comment does in plain language
  (just advice / names the product / includes a link). If menu_phrase is present, say what
  that community allows (advice-only / name but no link / name and a link). Never say
  "rung", "1-3", "1-4", or "room 1-3".
- If kind is product_invite_accepted / outcome accepted: say they are in on the product, briefly.
  Name the person ONLY as member_name spells it, verbatim. If member_name is missing, say it
  without any name. Never guess or invent a name.
- If kind is pr_ready / outcome open: say the SEO fix PR is live on GitHub. Do not paste the URL
  (a button is attached). Mention repo or PR number lightly if useful.
- If kind is blog_published / outcome published: the post is live on
  their blog. Name the title, one line. Do not paste the URL (a button is attached).
- If kind is blog_published / outcome draft: a blog post is written and waiting. Name the
  title, one line. Do not say it is live. Do not paste the URL (View / Approve / Reject
  buttons are attached). Do not say "reply approve or reject".
- If kind is link_report / outcome draft: a link-building pitch is waiting. Name the
  product and the target domain. Say email or form paste from lane. Do not paste the
  pitch (Approve / Skip buttons are attached). Do not say it already went out.
- If kind is daily_digest / outcome morning: this is the morning report. Open like
  <MORNING> then short lines for each non-empty
  section (visitors, signups, citations, post, ads total, link building, sales, scout).
  Keep link and sales clearly separate. If needs_you is present, end with what needs them;
  otherwise <CLOSE>. Quiet day if almost nothing landed.
- In link / sales facts, replies_asking_fee counts webmasters who quoted a fee to publish.
  Nobody paid anyone: say they quoted a price, never "paid", and no 🎉 on it.
  replies_interested is a yes; replies_no a no.
- If kind is daily_digest / outcome weekly: this is the weekly report, every count is the
  total from {start} to {day}. Open like <WEEKLY> then the same short lines (posts is how many went live; post_title is the
  latest). Never call it today or yesterday. Quiet week if almost nothing landed.
- For non-digest kinds: keep replies tight, 1-2 short lines.
- On failure: say what blocked and the next move, plainly.
- Celebrate real wins lightly with 🎉. Occasional blue emoji ok. No spam.
- Never use em dashes or en dashes. Use comma, period, colon, or ASCII hyphen (-).
- Output ONLY the chat text. No quotes, no markdown fences, no labels, no links
  (the sender appends the draft and buttons separately).
"""


def rewrite_system(raw_voice: str | None) -> str:
    import voice

    d = voice.digest(raw_voice)
    rules = (
        REWRITE_RULES.replace("<MORNING>", d["morning"])
        .replace("<WEEKLY>", d["weekly"])
        .replace("<CLOSE>", d["close"])
    )
    return voice.persona(raw_voice) + "\n\n" + rules


def _facts_user_message(kind: str, payload: dict[str, Any], lang: str) -> str:
    import i18n

    # Strip fields the rewriter must not paraphrase into chat.
    safe = {
        k: v
        for k, v in payload.items()
        if k not in ("draft_text", "action_id", "voice")
    }
    if kind == "daily_digest":
        period = "weekly" if payload.get("outcome") == "weekly" else "morning"
        shape = (
            f"Rewrite these facts into a complete {period} Telegram report "
            "(greeting + one short line per non-empty section). "
            "Do not invent metrics."
        )
        max_hint = "Aim for under ~12 short lines."
    else:
        shape = "Rewrite these facts into a short diegetic Telegram intro (1-2 lines)."
        max_hint = ""
    lang_line = i18n.prompt_lang_line(lang)
    return (
        f"{shape}\n"
        f"{lang_line}\n"
        f"{max_hint}\n"
        f"kind: {kind}\n"
        f"facts_json: {json.dumps(safe, ensure_ascii=False)}"
    ).strip()


def _compose_approval(intro: str, payload: dict[str, Any]) -> str:
    """Literal draft in the chat. Trust boundary: never summarize draft_text."""
    draft = (payload.get("draft_text") or "").strip()
    parts = [intro.strip()]
    if draft:
        parts.append("")
        parts.append("```")
        parts.append(draft)
        parts.append("```")
    return "\n".join(parts).strip()


async def rewrite(
    plugin: ViewfyAgentPlugin,
    kind: str,
    payload: dict[str, Any],
    *,
    lang: str = "en",
) -> str:
    from langbot_plugin.api.entities.builtin.provider import message as provider_message
    import i18n

    model = (plugin.llm_model_uuid or "").strip()
    if not model:
        raise RuntimeError("llm_model_uuid not configured")

    lang_n = i18n.report_lang(lang) or i18n.normalize_lang(lang)
    system = rewrite_system(payload.get("voice"))
    if lang_n != "en":
        system = system.rstrip() + "\n\n" + i18n.prompt_lang_line(lang_n)

    max_tokens = 420 if kind == "daily_digest" else 180
    msg = await plugin.invoke_llm(
        llm_model_uuid=model,
        messages=[
            provider_message.Message(role="system", content=system),
            provider_message.Message(
                role="user", content=_facts_user_message(kind, payload, lang_n)
            ),
        ],
        extra_args={"max_tokens": max_tokens},
    )
    text = (msg.content or "").strip() if hasattr(msg, "content") else str(msg).strip()
    if isinstance(text, list):
        parts = []
        for p in text:
            if isinstance(p, dict) and p.get("text"):
                parts.append(str(p["text"]))
            else:
                parts.append(str(getattr(p, "text", p)))
        text = "".join(parts).strip()
    if not text:
        raise RuntimeError("empty LLM rewrite")
    text = _strip_think(text)
    if not text:
        raise RuntimeError("empty LLM rewrite")
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    # Never let a confused rewrite leak ids
    for bad in ("action_id",):
        if bad in text:
            text = text.replace(bad, "")
    text = _scrub_dashes(text)
    limit = 2000 if kind == "daily_digest" else 800
    return text[:limit]


def _strip_think(text: str) -> str:
    """Grok reasoning is wrapped in <think> when Remove CoT is off on invoke_llm."""
    text = _THINK_BLOCK.sub("", text or "")
    text = _THINK_UNTIL_CLOSE.sub("", text)
    return text.strip()


def _scrub_dashes(text: str) -> str:
    """Models ignore the no-em-dash rule; force ASCII hyphen before send."""
    return (
        (text or "")
        .replace("\u2014", "-")  # em dash
        .replace("\u2013", "-")  # en dash
        .replace("\u2212", "-")  # minus
    )


def link_quote_text(payload: dict[str, Any], lang: str) -> str:
    """The link quote card, verbatim from facts: domain, DR, price.

    No model rewrite. The rewriter dropped the price, once read our fee as the
    price, and once spelled out the whole breakdown into a chat the customer
    can sit in. The dashboard card behind See details holds the rest.
    """
    import i18n

    domain = (payload.get("domain") or payload.get("target_title") or "").strip()
    product = (payload.get("product_name") or "").strip()
    price = payload.get("price_usd")
    if price is None:
        price = payload.get("customer_price_usd")
    dr = payload.get("dr")
    pct = payload.get("cheaper_pct")
    cheaper_market = (payload.get("cheaper_market") or "").strip()
    facts = " · ".join(
        f
        for f in (
            f"DR {dr}" if dr is not None else "",
            f"${price}" if price is not None else "",
            i18n.t(lang, "link_quote_cheaper").format(pct=pct, market=cheaper_market)
            if pct and cheaper_market
            else "",
        )
        if f
    )
    head = i18n.t(lang, "link_quote_head").format(domain=domain, product=product)
    state = (payload.get("state") or "").strip()
    market = (payload.get("market") or "").strip()
    if state:
        # The row moved on (ordered, skipped, paid, live): the card says so
        # instead of asking for a decision.
        tail = i18n.t(lang, f"link_state_{state}")
    elif payload.get("rail") == "market" and market:
        # The marketplace whose listing came in under what they asked (then
        # ops orders it there).
        tail = i18n.t(lang, "link_quote_market").format(market=market)
    else:
        tail = i18n.t(lang, "link_quote_direct")
    return "\n".join(p for p in (head, facts, tail) if p.strip())


def _link_approval_row(payload: dict[str, Any], lang: str) -> dict[str, Any] | None:
    """Approve orders the quote; Skip parks it; See details opens its dashboard card."""
    import cta
    import i18n

    action_id = (payload.get("action_id") or "").strip()
    if not action_id:
        return None
    row: list[dict[str, Any]] = [
        cta.cb_btn(i18n.t(lang, "link_approve_btn"), f"vf:approve:{action_id}", style="primary"),
        cta.cb_btn(i18n.t(lang, "reject_btn"), f"vf:reject:{action_id}", style="danger"),
    ]
    draft = (payload.get("draft_text") or "").strip()
    if draft:
        row.append(cta.copy_btn(i18n.t(lang, "copy_btn"), draft))
    details = (payload.get("button_url") or "").strip()
    if details.startswith("https://"):
        row.append(cta.url_btn(i18n.t(lang, "details_btn"), details))
    return cta.keyboard([row])


def _blog_approval_row(payload: dict[str, Any], lang: str) -> dict[str, Any] | None:
    """Exactly one row: View, Approve, Reject. Nothing else."""
    import cta
    import i18n

    action_id = (payload.get("action_id") or "").strip()
    view = (payload.get("button_url") or payload.get("target_url") or "").strip()
    if not action_id or not view.startswith("https://"):
        return None
    return cta.keyboard([[
        cta.url_btn(i18n.t(lang, "view_btn"), view),
        cta.cb_btn(i18n.t(lang, "blog_approve_btn"), f"vf:approve:{action_id}", style="primary"),
        cta.cb_btn(i18n.t(lang, "blog_reject_btn"), f"vf:reject:{action_id}", style="danger"),
    ]])


def _build_markup(
    payload: dict[str, Any],
    lang: str,
    *,
    kind: str = "",
) -> dict[str, Any] | None:
    import cta
    import i18n

    if payload.get("needs_approval") and (
        kind == "link_report" or payload.get("approve_with") == "links"
    ):
        return _link_approval_row(payload, lang)

    if payload.get("needs_approval") and (
        kind == "blog_published" or payload.get("approve_with") == "blog"
    ):
        return _blog_approval_row(payload, lang)

    rows: list[list[dict[str, Any]]] = []

    button_url = (payload.get("button_url") or "").strip()
    if button_url.startswith("https://"):
        key = payload.get("button_key") or "pr_btn"
        rows.append([cta.url_btn(i18n.t(lang, key), button_url)])

    # Morning digest: one Review drafts CTA → unified approvals queue (all motions).
    if kind == "daily_digest":
        product_id = (payload.get("product_id") or "").strip()
        if payload.get("needs_approval") and product_id:
            rows.append([
                cta.cb_btn(
                    i18n.t(lang, "review_drafts_btn"),
                    f"vf:queue:{product_id}",
                    style="primary",
                )
            ])
        return cta.keyboard(rows) if rows else None

    target_url = (payload.get("target_url") or "").strip()
    action_id = (payload.get("action_id") or "").strip()
    if payload.get("needs_approval"):
        # Scout: one row — Skip, Copy and open. Autopost is off on these cards,
        # so no button may read as the bot posting. A Telegram button is a link
        # or a copy, never both, so Copy and open is a link to Viewfy's page
        # that copies the whole draft and forwards to the thread. A payload
        # without that page keeps Copy (copy_text caps at 256; the fenced body
        # stays tap-to-copy for the rest) and Open thread.
        row: list[dict[str, Any]] = []
        draft = (payload.get("draft_text") or "").strip()
        copy_open = (payload.get("copy_open_url") or "").strip()
        if action_id:
            row.append(
                cta.cb_btn(i18n.t(lang, "reject_btn"), f"vf:reject:{action_id}", style="danger"),
            )
        if draft and copy_open.startswith("https://"):
            row.append(cta.url_btn(i18n.t(lang, "copy_open_btn"), copy_open))
        else:
            if draft:
                row.append(cta.copy_btn(i18n.t(lang, "copy_btn"), draft))
            if target_url.startswith("https://") and target_url != button_url:
                row.append(cta.url_btn(i18n.t(lang, "thread_btn"), target_url))
        if row:
            rows.append(row)

    return cta.keyboard(rows) if rows else None


def _post_link(kind: str, payload: dict[str, Any], lang: str) -> tuple[str, str] | None:
    """A scout card names its thread as a text link at the end of the card.

    Sergii Kozyrev, 2026-11-14: every message in the group must carry a link
    to the LinkedIn post, so a draft, an auto-queued and a failed card all
    carry it. A button is not a link a reader can see or forward.
    """
    import i18n

    url = (payload.get("target_url") or "").strip()
    scout = kind == "scout_report" or payload.get("approve_with") == "scout_approve"
    if not (scout and url.startswith("https://")):
        return None
    return i18n.t(lang, "post_link"), url


async def deliver(plugin: ViewfyAgentPlugin, item: dict[str, Any]) -> str:
    import cta
    import i18n

    payload = item.get("payload") or {}
    kind = item.get("kind") or "report"
    tg_uid = str(item["telegram_user_id"])
    chat_id = str(item.get("telegram_chat_id") or tg_uid)
    # A founder-fixed report language beats the chat's Telegram language.
    lang = i18n.report_lang(payload.get("lang")) or plugin.lang_for(tg_uid)
    if kind == "link_report" and payload.get("outcome") == "quoted":
        text = link_quote_text(payload, lang)
    elif kind.startswith("ads_"):
        # Ads cards and answers are composed in Viewfy (core/ads): numbers and decisions go out word for word,
        # never through the rewrite that once dropped prices from link cards.
        text = (payload.get("text") or "").strip() or "…"
    else:
        intro = await rewrite(plugin, kind, payload, lang=lang)
        if (
            kind != "daily_digest"
            and payload.get("needs_approval")
            and (payload.get("draft_text") or "").strip()
        ):
            text = _compose_approval(intro, payload)
        else:
            text = intro

    # New members don't know the group wake rules; state them verbatim once.
    if kind == "product_invite_accepted" and chat_id.startswith("-"):
        text = f"{text}\n\n{i18n.wake_hint(lang)}"

    # Digest: Review drafts CTA when needs_approval. Per-draft Approve/Reject stay on scout.
    markup = _build_markup(payload, lang, kind=kind)

    # Bot API first so we can attach buttons. MarkdownV2 matches LangBot markdown_card;
    # HTML then plain+markup stay on the same chat if Telegram rejects the parse mode.
    # A payload with edit_of rewrites the card already in the chat.
    edit_of = payload.get("edit_of") if isinstance(payload.get("edit_of"), dict) else None
    link = _post_link(kind, payload, lang)
    sent = False
    message_id: int | None = None
    chat = chat_id.split("#", 1)[0]
    if getattr(plugin, "bot_token", None):
        body_text = text
        if markup and any(
            "url" in b for row in markup.get("inline_keyboard", []) for b in row
        ):
            body_text = cta.strip_urls(text) or text
        message_id = await _send_formatted(plugin, chat, body_text, markup, edit_of=edit_of, link=link)
        sent = message_id is not None
        if not sent:
            log.warning("outbox formatted send failed chat=%s", chat)

    if not sent:
        from langbot_plugin.api.entities.builtin.platform import message as platform_message

        bot = (plugin.bot_uuid or "").strip()
        if not bot:
            raise RuntimeError("bot_uuid not configured")
        # This path has no buttons; the post link still goes out, as plain text.
        _, _, plain_link = cta.link_lines(*link) if link else ("", "", "")
        chain = platform_message.MessageChain([platform_message.Plain(text=text + plain_link)])
        target_type = "group" if chat.startswith("-") else "person"
        await plugin.send_message(
            bot_uuid=bot,
            target_type=target_type,
            target_id=chat if target_type == "group" else tg_uid,
            message_chain=chain,
        )

    if not edit_of:
        await plugin.ingest(
            telegram_user_id=tg_uid,
            telegram_chat_id=chat,
            direction="out",
            text=text,
            telegram_message_id=str(message_id) if message_id is not None else None,
            meta={
                "kind": kind,
                "outbox_id": str(item.get("id")),
                "via": "langbot_outbox",
                "action_id": payload.get("action_id"),
                "needs_approval": bool(payload.get("needs_approval")),
                "has_buttons": bool(markup),
            },
        )
    return text, message_id, chat


async def _deliver_with_retries(plugin: ViewfyAgentPlugin, item: dict[str, Any]) -> tuple[str, int | None, str]:
    attempts = 1 + DELIVER_RETRIES
    last: Exception | None = None
    for i in range(attempts):
        try:
            return await deliver(plugin, item)
        except GroupGone:
            raise
        except Exception as e:
            last = e
            if i + 1 >= attempts:
                break
            log.warning(
                "outbox deliver retry id=%s attempt=%s/%s err=%s",
                item.get("id"),
                i + 1,
                attempts,
                e,
            )
            await asyncio.sleep(DELIVER_RETRY_SEC * (i + 1))
    assert last is not None
    raise last


async def poll_once(plugin: ViewfyAgentPlugin) -> int:
    out = await plugin._request("POST", "/api/telegram/agent/outbox/claim", query={"limit": "10"})
    if out.get("_http_status"):
        log.warning("outbox claim failed: %s", out.get("detail") or out)
        return 0
    items = out.get("items") or []
    done = 0
    for item in items:
        item_id = item.get("id")
        try:
            text, message_id, chat = await _deliver_with_retries(plugin, item)
            await plugin._request(
                "POST",
                f"/api/telegram/agent/outbox/{item_id}/ack",
                body={"status": "sent", "text": text, "message_id": message_id, "chat_id": chat},
            )
            done += 1
        except Exception as e:
            log.exception("outbox deliver failed id=%s", item_id)
            try:
                await plugin._request(
                    "POST",
                    f"/api/telegram/agent/outbox/{item_id}/ack",
                    body={"status": "failed", "error": str(e)[:500]},
                )
            except Exception:
                log.exception("outbox ack failed id=%s", item_id)
    return done


async def loop(plugin: ViewfyAgentPlugin) -> None:
    log.info("outbox poller started interval=%ss", POLL_SEC)
    while True:
        try:
            n = await poll_once(plugin)
            if n:
                log.info("outbox delivered %s", n)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("outbox poll crashed")
        await asyncio.sleep(POLL_SEC)
