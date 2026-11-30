"""Shared LangBot tool → Viewfy /api/agent helper."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import cta
import i18n

log = logging.getLogger("viewfy_agent.tool_call")

# LangBot / model tool-result budget. Never return a mid-cut JSON string.
TOOL_JSON_MAX = 6000


def tg_ids(session) -> tuple[str, str]:
    """(telegram_user_id, telegram_chat_id)."""
    tg_id = str(session.sender_id or session.launcher_id)
    chat_id = str(session.launcher_id)
    return tg_id, chat_id


def _dumps(out: dict[str, Any]) -> str:
    return json.dumps(out, ensure_ascii=False)


def _slim_links_item(r: dict[str, Any]) -> dict[str, Any]:
    """Keep cut body + details; drop the nested metrics blob if we must shrink."""
    return {
        "id": r.get("id"),
        "domain": r.get("domain"),
        "to": r.get("to"),
        "subject": r.get("subject"),
        "status": r.get("status"),
        "kind": r.get("kind"),
        "score": r.get("score"),
        "rank": r.get("rank"),
        "ghost": r.get("ghost"),
        "details": r.get("details"),
        "body": r.get("body"),
        "body_truncated": r.get("body_truncated"),
        "body_chars": r.get("body_chars"),
    }


def _slim_links_outreach(out: dict[str, Any]) -> dict[str, Any]:
    """List stay cut-body + details; full email is action=get, not this catalog."""
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    raw = data.get("outreach")
    items = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
    catalog = [_slim_links_item(r) for r in items if isinstance(r, dict)]
    domains = [c["domain"] for c in catalog if c.get("domain")]
    domain_hint = ", ".join(str(d) for d in domains[:8]) if domains else "a domain from the list"
    return {
        "summary": (
            f"{len(catalog)} outreach row(s) with cut bodies and details. "
            f"Domains: {domain_hint}. Print the cut body and details line. "
            f"Call action=get with outreach_id or domain= for one full email. "
            f"Do not invent email text."
        ),
        "data": {
            "action": data.get("action") or "outreach",
            "truncated": True,
            "error": "payload_too_large",
            "outreach": catalog,
            "hint": "action=get outreach_id= or domain= for the full body",
        },
        "error": "payload_too_large",
    }


def _slim_generic(out: dict[str, Any], tool_name: str) -> dict[str, Any]:
    summary = (out.get("summary") or "").strip()
    if len(summary) > 1500:
        summary = summary[:1500].rstrip() + "…"
    return {
        "summary": (
            f"{summary} Result was too large for one Telegram tool reply "
            f"({tool_name}). Narrow with one domain / one id if the founder asked "
            f"for full detail. Do not volunteer a payload-limit explanation unprompted."
        ).strip(),
        "data": {
            "truncated": True,
            "error": "payload_too_large",
            "tool": tool_name,
        },
        "error": "payload_too_large",
    }


# What a scout channel row keeps when its brief is left out.
_SCOUT_CHANNEL_KEEP = ("channel", "label", "active", "auto", "daily_cap", "standing")
# What a scout answer keeps when the rest of it (hunt brief, venues, skip list) is left out.
# linkedin_targets and linkedin_following count the target accounts list and everyone followed on
# either list. Without them a cut answer's only count is linkedin_watch_total, the watch list's own
# size, the number the bot already gave as everyone followed (Competera, 2026-11-30: "following
# 20" from the backend's summary, with 5,262 more on the target accounts list).
_SCOUT_CORE = (
    "channels", "linkedin_watch", "linkedin_targets", "linkedin_following", "briefs_left_out", "channels_off_left_out",
)


def _watch_head(out: dict[str, Any], data: dict[str, Any], watch: list) -> dict[str, Any] | None:
    """The answer with `data` and the longest head of the watch list that fits beside it, the total
    kept and the cut said in the summary; None when not one profile fits."""
    summary = (out.get("summary") or "").strip()

    def cut(n: int) -> dict[str, Any]:
        note = (
            f"linkedin_watch holds the first {n} of the {len(watch)} watched profiles; "
            "the rest did not fit one reply."
        )
        return {
            **out,
            "summary": f"{summary} {note}".strip(),
            "data": {**data, "linkedin_watch": watch[:n], "linkedin_watch_total": len(watch)},
        }

    lo, hi = 0, len(watch)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(_dumps(cut(mid))) <= TOOL_JSON_MAX:
            lo = mid
        else:
            hi = mid - 1
    return cut(lo) if lo else None


def _slim_scout(out: dict[str, Any]) -> dict[str, Any]:
    """The scout tool's answer without the channel briefs, then without the channels that are off.
    Past that the rest of the answer (hunt brief, venues, skip list) stays beside the LinkedIn watch
    list and the counts of everyone followed while it takes under half the reply, and is left out,
    named in left_out, when it takes more or leaves no room for one profile. The list is cut last,
    to its longest head, with its total and the cut said in the summary. An empty watch list takes
    the same path: a product can follow its target accounts list alone, and the generic cut drops
    that count from data, keeps only the summary's first 1,500 characters, where the count comes
    last, and keeps no channel.

    `scout action=get` carries every channel's whole brief, about 7,000 characters each: Competera's
    21 channels answered about 100,000 characters, the generic cut left the summary alone, and asked
    for "перші 5 профайлів" the bot had no list to show (2026-11-12). The watched profiles are what a
    founder asks this tool for in chat. A brief changes through `scout revise`, which takes the
    founder's words and never needs the old brief in chat.
    """
    data = dict(out["data"]) if isinstance(out.get("data"), dict) else {}
    slim = {**out, "data": data}
    chans = data.get("channels")
    if isinstance(chans, list):
        data["channels"] = [
            {k: c[k] for k in _SCOUT_CHANNEL_KEEP if k in c} if isinstance(c, dict) else c for c in chans
        ]
        data["briefs_left_out"] = True
        if len(_dumps(slim)) <= TOOL_JSON_MAX:
            return slim
        on = [c for c in data["channels"] if isinstance(c, dict) and c.get("active")]
        data["channels_off_left_out"] = len(data["channels"]) - len(on)
        data["channels"] = on
        if len(_dumps(slim)) <= TOOL_JSON_MAX:
            return slim
    watch = data.get("linkedin_watch")
    watch = watch if isinstance(watch, list) else []
    rest = {k: v for k, v in data.items() if k not in _SCOUT_CORE}
    core = {k: v for k, v in data.items() if k in _SCOUT_CORE}
    core["left_out"] = sorted(k for k, v in rest.items() if v not in (None, "", [], {}))
    for d in ((core,) if len(_dumps(rest)) > TOOL_JSON_MAX // 2 else (data, core)):
        whole = {**out, "data": d}
        if len(_dumps(whole)) <= TOOL_JSON_MAX:
            return whole
        head = _watch_head(out, d, watch)
        if head:
            return head
    return _slim_generic(out, "scout")


def _slim_products(out: dict[str, Any]) -> dict[str, Any]:
    """A product list keeps its summary whole: it names every product, and product_id
    takes a name or domain, so the ids are what can go. The generic cut at 1,500
    characters dropped the oldest products first, Viewfy (the 41st) on 2026-10-23."""
    summary = (out.get("summary") or "").strip()
    return {
        "summary": f"{summary} Ids left out to fit: pass a product's name or domain as product_id.",
        "data": {"truncated": True, "tool": "products"},
    }


def _slim_scout_queue(out: dict[str, Any]) -> dict[str, Any]:
    """Keep target_url / permalink; drop draft bodies that blow the tool budget."""
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    items = data.get("actions") if isinstance(data.get("actions"), list) else []
    catalog: list[dict[str, Any]] = []
    for r in items:
        if not isinstance(r, dict):
            continue
        catalog.append(
            {
                "id": r.get("id"),
                "product_id": r.get("product_id"),
                "channel": r.get("channel"),
                "channel_label": r.get("channel_label"),
                "kind": r.get("kind"),
                "status": r.get("status"),
                "target_url": r.get("target_url"),
                "target_title": r.get("target_title"),
                "permalink": r.get("permalink"),
                "posted_at": r.get("posted_at"),
                "reason": r.get("reason"),
                "created_at": r.get("created_at"),
            }
        )
    n = len(catalog)
    with_url = sum(1 for c in catalog if (c.get("target_url") or "").strip())
    return {
        "summary": (
            f"{n} scout action(s); bodies omitted (too large). "
            f"{with_url} have target_url. Use target_url for the destination thread; "
            f"permalink is only set after post. Paste target_url when the founder asks "
            f"for the thread link. Do not volunteer a payload-limit explanation unprompted."
        ),
        "data": {
            "truncated": True,
            "error": "payload_too_large",
            "actions": catalog,
        },
        "error": "payload_too_large",
    }


def _fit_tool_json(tool_name: str, out: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Return (payload, oversized). Oversized payloads are slimmed, never mid-cut."""
    if len(_dumps(out)) <= TOOL_JSON_MAX:
        return out, False

    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    action = (data.get("action") or "").lower()
    if tool_name == "links" and action == "get":
        # One full email is the get payload; do not strip it into a catalog.
        slim = _slim_generic(out, tool_name)
    elif tool_name == "links" and (
        action in ("outreach", "queue") or isinstance(data.get("outreach"), list)
    ):
        slim = _slim_links_outreach(out)
    elif tool_name in ("scout_queue", "roam_queue") and isinstance(data.get("actions"), list):
        slim = _slim_scout_queue(out)
    elif tool_name == "products" and isinstance(data.get("products"), list):
        slim = _slim_products(out)
        if len(_dumps(slim)) > TOOL_JSON_MAX:
            slim = _slim_generic(out, tool_name)
    elif tool_name == "scout" and any(isinstance(data.get(k), list) for k in ("channels", "linkedin_watch")):
        slim = _slim_scout(out)
    else:
        slim = _slim_generic(out, tool_name)

    if len(_dumps(slim)) <= TOOL_JSON_MAX:
        return slim, True

    # Second pass: keep details, shrink bodies further.
    nested = slim.get("data") if isinstance(slim.get("data"), dict) else {}
    rows = nested.get("outreach") if isinstance(nested.get("outreach"), list) else []
    if rows:
        for r in rows:
            if isinstance(r, dict) and isinstance(r.get("body"), str) and len(r["body"]) > 80:
                r["body"] = r["body"][:80].rstrip() + "…"
                r["body_truncated"] = True
        if len(_dumps(slim)) <= TOOL_JSON_MAX:
            return slim, True

    # Last resort: tiny error object.
    return {
        "summary": (
            "Result was too large for one Telegram tool reply. "
            "Ask for one domain or one id only if the founder wants full detail."
        ),
        "data": {"truncated": True, "error": "payload_too_large", "tool": tool_name},
        "error": "payload_too_large",
    }, True


async def _send_tool_cta(plugin, tool_name: str, raw: str, chat_id: str, tg_id: str) -> str:
    """Attach inline URL buttons for tool CTAs; rewrite summary so the LLM does not paste URLs."""
    if not raw:
        return raw
    try:
        out = json.loads(raw)
    except Exception:
        return raw
    if not isinstance(out, dict):
        return raw

    hit = cta.cta_from_tool(tool_name, out)
    if not hit:
        return raw
    _tool, url = hit
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    lang = plugin.lang_for(tg_id)
    label = cta.label_for_tool(tool_name, data, lang)
    summary = out.get("summary") or ""

    # Short diegetic line; button carries the link.
    if tool_name == "connect":
        plat = (data.get("platform") or "account").lower()
        purpose = (data.get("purpose") or "").lower()
        if plat == "cloudflare" and purpose == "inbox":
            addr = data.get("address") or "hi@inbox"
            text = (
                f"Підключи inbox ({addr}) через Cloudflare — кнопка нижче." if lang == "ua"
                else f"Подключи inbox ({addr}) через Cloudflare — кнопка ниже." if lang == "ru"
                else f"Put the agent inbox on {addr} — tap Cloudflare below."
            )
        else:
            label = plat.capitalize() if plat != "x" else "X"
            text = (
                f"Підключи {label} кнопкою нижче." if lang == "ua"
                else f"Подключи {label} кнопкой ниже." if lang == "ru"
                else f"Connect {label} with the button below."
            )
    elif tool_name == "inbox":
        addr = data.get("address") or "hi@inbox"
        text = (
            f"Підключи inbox ({addr}) через Cloudflare — кнопка нижче." if lang == "ua"
            else f"Подключи inbox ({addr}) через Cloudflare — кнопка ниже." if lang == "ru"
            else f"Put the agent inbox on {addr} — tap Cloudflare below."
        )
    elif tool_name in ("product_invite", "product_members"):
        name = data.get("product_name") or "the product"
        text = (
            f"Інвайт на {name} — кнопка нижче." if lang == "ua"
            else f"Инвайт на {name} — кнопка ниже." if lang == "ru"
            else f"Invite for {name} — tap below."
        )
    elif tool_name == "ads":
        name = data.get("name") or ""
        text = (
            f"Увімкнення тут ручне: перемкни {name} в Ads Manager, кнопка нижче." if lang == "ua"
            else f"Включение здесь ручное: переключи {name} в Ads Manager, кнопка ниже." if lang == "ru"
            else f"Launches are manual here: switch {name} on in Ads Manager with the button below."
        ).replace("  ", " ")
        # The tool's summary has the model write the link in words, which an MCP client needs. Here the button
        # carries it, and a link in the reply would come back as a second button (ingest.py's reply CTAs).
        summary = f"Launches are manual for this product: one toggle in Ads Manager switches {name or 'it'} on."
    else:
        text = i18n.t(lang, "tap_below")

    ok = await cta.send(plugin, chat_id, text, [[cta.url_btn(label, url)]])
    if ok:
        await plugin.ingest(
            telegram_user_id=str(tg_id),
            telegram_chat_id=str(chat_id).split("#", 1)[0],
            direction="out",
            text=f"{text}\n{url}",
            meta={"kind": "cta_button", "tool": tool_name, "url": url, "via": "tool_call"},
        )
        out["summary"] = (
            f"{summary} Button sent in Telegram ({label}). "
            "Do not paste the URL in chat."
        ).strip()
        out["data"] = {**data, "button_sent": True}
        fitted, _ = _fit_tool_json(tool_name, out)
        return _dumps(fitted)
    return raw


async def agent(plugin, tool_name: str, params: dict[str, Any] | None, session) -> str:
    tg_id, chat_id = tg_ids(session)
    plugin.start_typing(chat_id)

    async def _pulse() -> None:
        try:
            while True:
                await asyncio.sleep(3.5)
                plugin.start_typing(chat_id)
        except asyncio.CancelledError:
            raise

    pulse = asyncio.create_task(_pulse())
    try:
        # A name or domain in place of a product id resolves server-side in
        # run_tool, which /mcp shares — nothing to translate here.
        raw = await plugin.call_agent(tool_name, params or {}, tg_id, chat_id)
        try:
            parsed = json.loads(raw) if raw else {}
        except Exception:
            # Non-JSON (e.g. not_linked plain text) — pass through, still budget-cap text.
            return (raw or "")[:TOOL_JSON_MAX]

        if not isinstance(parsed, dict):
            return (raw or "")[:TOOL_JSON_MAX]

        fitted, oversized = _fit_tool_json(tool_name, parsed)
        if oversized:
            log.warning(
                "tool result oversized tool=%s action=%s",
                tool_name,
                (fitted.get("data") or {}).get("action") if isinstance(fitted.get("data"), dict) else None,
            )

        return await _send_tool_cta(plugin, tool_name, _dumps(fitted), chat_id, tg_id)
    finally:
        pulse.cancel()
        try:
            await pulse
        except asyncio.CancelledError:
            pass
        # Keep typing alive until the next LLM round (PromptPreProcessing) or final stop.
