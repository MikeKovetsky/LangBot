"""EN / UA / RU copy for Viewfy Telegram agent (LangBot plugin)."""
from __future__ import annotations

import re

Lang = str  # en | ua | ru

_LC_RE = re.compile(r"\|lc=([A-Za-z]{2,8}(?:-[A-Za-z0-9]+)?)(?:\||$)")
# Ukrainian-only letters; Russian-only letters (rough but good enough for chat).
_UA_RE = re.compile(r"[іІїЇєЄґҐ]")
_RU_RE = re.compile(r"[ыЫэЭъЪёЁ]")
_CYR_RE = re.compile(r"[\u0400-\u04FF]")

LANG_NAMES = {"en": "English", "ua": "Ukrainian", "ru": "Russian"}
# A report language the founder fixed on the product (Viewfy
# core/notify/schedule.LANGS). Chat replies stay en | ua | ru.
REPORT_LANG_NAMES = {
    **LANG_NAMES,
    "es": "Spanish",
    "pt": "Portuguese",
    "ro": "Romanian",
    "cs": "Czech",
    "pl": "Polish",
    "de": "German",
    "fr": "French",
    "it": "Italian",
    "tr": "Turkish",
}


def normalize_lang(raw: str | None) -> Lang:
    if not isinstance(raw, str) or not raw.strip():
        return "en"
    primary = raw.strip().lower().replace("_", "-").split("-", 1)[0]
    if primary in ("uk", "ua"):
        return "ua"
    if primary == "ru":
        return "ru"
    if primary == "en":
        return "en"
    return "en"


def report_lang(raw: str | None) -> Lang | None:
    """The payload's fixed report language, or None to use the chat's."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    code = raw.strip().lower().replace("_", "-").split("-", 1)[0]
    code = "ua" if code == "uk" else code
    return code if code in REPORT_LANG_NAMES else None


def lang_from_remark(remark: str | None) -> Lang | None:
    """Return normalized lang from |lc=xx, or None if no lc marker."""
    if not remark:
        return None
    m = _LC_RE.search(str(remark))
    if not m:
        return None
    return normalize_lang(m.group(1))


def lang_from_text(text: str | None) -> Lang | None:
    """Infer ua/ru from message script. None if no signal."""
    if not text or not _CYR_RE.search(text):
        return None
    if _UA_RE.search(text):
        return "ua"
    if _RU_RE.search(text):
        return "ru"
    # Shared Cyrillic (e.g. вюфай) — prefer Ukrainian for Viewfy dogfood.
    return "ua"


def lang_from_event(event) -> Lang | None:
    """Pull language_code from Friend.remark or GroupMember.special_title (|lc=)."""
    try:
        sender = getattr(getattr(event, "message_event", None), "sender", None)
        if sender is None:
            return None
        for attr in ("remark", "special_title", "member_name", "nickname"):
            raw = getattr(sender, attr, None)
            got = lang_from_remark(raw)
            if got:
                return got
        return None
    except Exception:
        return None


def resolve_lang(
    *,
    event=None,
    text: str | None = None,
    previous: Lang | None = None,
) -> Lang:
    """Client lc > message script > previous memory > en."""
    from_event = lang_from_event(event) if event is not None else None
    if from_event and from_event != "en":
        return from_event
    from_text = lang_from_text(text)
    if from_text:
        return from_text
    if from_event:
        return from_event
    if previous in ("ua", "ru", "en"):
        return previous  # type: ignore[return-value]
    return "en"


def t(lang: Lang, key: str) -> str:
    table = STRINGS.get(lang) or STRINGS["en"]
    return table.get(key) or STRINGS["en"].get(key) or key


def warm(lang: Lang) -> str:
    return t(lang, "warm")


def connect_btn(lang: Lang) -> str:
    return t(lang, "connect_btn")


def pr_btn(lang: Lang) -> str:
    return t(lang, "pr_btn")


def prepare_fail(lang: Lang, err: str) -> str:
    _ = err
    return t(lang, "prepare_fail")


def not_linked(lang: Lang, url: str = "") -> str:
    # url kept for call-site compat; copy uses the Connect button, not a pasted link.
    _ = url
    return t(lang, "not_linked")


def not_linked_nostart(lang: Lang) -> str:
    return t(lang, "not_linked_nostart")


def invite_offer(
    lang: Lang,
    *,
    name: str,
    domain: str = "",
    hours: int = 48,
) -> str:
    """Canned product-invite: tap the button to join the team. No TTL/domain noise."""
    _ = domain, hours
    label = (name or "").strip() or "the product"
    tpl = t(lang, "invite_offer")
    if "{name}" in tpl:
        return tpl.format(name=label)
    return tpl


def invite_claimed(lang: Lang, *, name: str) -> str:
    """The bot DM's line above the invitee's own Join (sign-in) button."""
    return t(lang, "invite_claimed").format(name=(name or "").strip() or "the product")


def connect_offer(lang: Lang) -> str:
    return t(lang, "connect_offer")


def wake_hint(lang: Lang) -> str:
    """How to get a reply in a group. Appended verbatim, never LLM-rewritten."""
    return t(lang, "wake_hint")


def prompt_lang_line(lang: Lang) -> str:
    name = REPORT_LANG_NAMES.get(lang, "English")
    return (
        f"LANGUAGE LOCK: reply entirely in {name} ({lang}). "
        f"Every line of every reply — greetings, status, metrics, lists, CTAs, errors — "
        f"must be {name}. Do not switch to English mid-thread. "
        f"Keep product names and URLs unchanged; translate labels around them."
    )


STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "warm": (
            "Hey, I'm Viewfy 💙\n\n"
            "I get you users while you ship: find the threads, draft the reply, write the blog.\n\n"
            "Tap Connect Viewfy to link your account, then ask me what's next."
        ),
        "connect_btn": "💙 Connect Viewfy",
        "connect_github_btn": "Connect GitHub",
        "connect_x_btn": "Connect X",
        "connect_cf_btn": "Connect Cloudflare",
        "connect_cf_inbox_btn": "Connect Cloudflare for inbox",
        "pr_btn": "Open PR",
        "ads_open_btn": "Open in Ads Manager",
        "post_btn": "Read the post",
        "view_btn": "View",
        "invite_btn": "Join",
        "invite_offer": "I sent you an invite to our team.",
        "invite_claimed": "Here's your invite to {name}. Tap Join and sign in.",
        "invite_not_yours": (
            "This Join button is for another member of the group, so it can't sign you in. "
            "To get your own, mention me in the group."
        ),
        "invite_gone": "This invite has expired or was already used.",
        "connect_offer": "Link Telegram to Viewfy to continue.",
        "thread_btn": "Open thread",
        "open_btn": "Open",
        "copy_btn": "Copy draft",
        "copy_open_btn": "Copy and open",
        "post_link": "Open the post",
        "approve_btn": "Queue it",
        "reject_btn": "Skip",
        "skip_late": "That draft was already handled, so there was nothing to skip.",
        "skip_failed": "I couldn't confirm that skip, so the draft may still be waiting. Reply to its card with \"skip\" and I'll try again.",
        "blog_approve_btn": "Approve",
        "blog_reject_btn": "Reject",
        "link_approve_btn": "Approve",
        "details_btn": "See details",
        # Link quote card: facts only, no rewrite. {facts} is "DR 63 · $98".
        "link_quote_head": "{domain} for {product}",
        "link_quote_direct": "The publisher's price. Approve orders it.",
        "link_quote_market": "Listed on {market} for less than direct. Approve orders it.",
        "link_quote_cheaper": "{pct}% cheaper than on {market}",
        "link_state_ordered": "Ordered ✓ · Viewfy is placing it.",
        "link_state_skipped": "Skipped ✕",
        "link_state_paid": "Paid ✓ · waiting for the article to go live.",
        "link_state_live": "Live ✓",
        "review_drafts_btn": "Review drafts",
        "tap_below": "👇",
        "prepare_fail": (
            "Couldn't create that link. Try again in a minute."
        ),
        "not_linked": (
            "Your Telegram is not linked to Viewfy yet.\n\n"
            "Tap Connect Viewfy below, then try again."
        ),
        "not_linked_nostart": (
            "Your Telegram is not linked to Viewfy yet. "
            "Send /start and tap Connect Viewfy."
        ),
        "tool_payload_too_large": (
            "Those full emails are too chunky for one Telegram reply. "
            "Name one site (like smash.vc) and I'll paste that draft."
        ),
        "wake_hint": (
            "In groups I only answer when addressed: tag @viewfy_ai_bot, "
            "reply to one of my messages, or say \"viewfy\"."
        ),
    },
    "ua": {
        "warm": (
            "Привіт, я Viewfy 💙\n\n"
            "Я приводжу користувачів, поки ти шипиш: знаходжу треди, пишу відповідь, веду блог.\n\n"
            "Натисни «Підключити Viewfy», щоб привʼязати акаунт — і питай, що далі."
        ),
        "connect_btn": "💙 Підключити Viewfy",
        "connect_github_btn": "Підключити GitHub",
        "connect_x_btn": "Підключити X",
        "connect_cf_btn": "Підключити Cloudflare",
        "connect_cf_inbox_btn": "Cloudflare для inbox",
        "pr_btn": "Відкрити PR",
        "ads_open_btn": "Відкрити в Ads Manager",
        "post_btn": "Читати пост",
        "view_btn": "Відкрити",
        "invite_btn": "Приєднатись",
        "invite_offer": "Я вислав тобі інвайт в нашу команду.",
        "invite_claimed": "Твій інвайт у {name}. Натисни «Приєднатись» і увійди.",
        "invite_not_yours": (
            "Ця кнопка «Приєднатись» для іншого учасника групи, тож увійти через неї не вийде. "
            "Щоб отримати свою, тегни мене в групі."
        ),
        "invite_gone": "Цей інвайт уже недійсний: термін минув або ним уже скористались.",
        "connect_offer": "Привʼяжи Telegram до Viewfy, щоб продовжити.",
        "thread_btn": "Відкрити тред",
        "open_btn": "Відкрити",
        "copy_btn": "Скопіювати",
        "copy_open_btn": "Скопіювати і відкрити",
        "post_link": "Відкрити допис",
        "approve_btn": "В чергу",
        "reject_btn": "Пропустити",
        "skip_late": "Цей драфт уже опрацьований, тож пропускати нічого.",
        "skip_failed": "Не вдалося підтвердити пропуск, драфт може ще чекати. Відповідай на його картку «пропусти», і я спробую ще раз.",
        "blog_approve_btn": "Підтвердити",
        "blog_reject_btn": "Відхилити",
        "link_approve_btn": "Підтвердити",
        "details_btn": "Детальніше",
        "link_quote_head": "{domain} для {product}",
        "link_quote_direct": "Ціна від видавця. Підтвердити = замовити.",
        "link_quote_market": "Через {market}: дешевше, ніж напряму. Підтвердити = замовити.",
        "link_quote_cheaper": "на {pct}% дешевше, ніж на {market}",
        "link_state_ordered": "Замовлено ✓ · Viewfy розміщує.",
        "link_state_skipped": "Пропущено ✕",
        "link_state_paid": "Оплачено ✓ · чекаємо публікацію.",
        "link_state_live": "Опубліковано ✓",
        "review_drafts_btn": "Переглянути драфти",
        "tap_below": "👇",
        "prepare_fail": (
            "Не вдалося створити посилання. Спробуй ще раз за хвилину."
        ),
        "not_linked": (
            "Telegram ще не привʼязано до Viewfy.\n\n"
            "Натисни «Підключити Viewfy» нижче і спробуй знову."
        ),
        "not_linked_nostart": (
            "Telegram ще не привʼязано до Viewfy. "
            "Надішли /start і натисни «Підключити Viewfy»."
        ),
        "tool_payload_too_large": (
            "Усі повні імейли разом не влазять в один меседж. "
            "Назви один сайт (типу smash.vc) — скину той драфт."
        ),
        "wake_hint": (
            "У групах я відповідаю тільки коли до мене звертаються: тегни "
            "@viewfy_ai_bot, відповідай на моє повідомлення або напиши «вюфай»."
        ),
    },
    "ru": {
        "warm": (
            "Привет, я Viewfy 💙\n\n"
            "Я привожу пользователей, пока ты шипишь: нахожу треды, пишу ответ, веду блог.\n\n"
            "Нажми «Подключить Viewfy», чтобы привязать аккаунт — и спрашивай, что дальше."
        ),
        "connect_btn": "💙 Подключить Viewfy",
        "connect_github_btn": "Подключить GitHub",
        "connect_x_btn": "Подключить X",
        "connect_cf_btn": "Подключить Cloudflare",
        "connect_cf_inbox_btn": "Cloudflare для inbox",
        "pr_btn": "Открыть PR",
        "ads_open_btn": "Открыть в Ads Manager",
        "post_btn": "Читать пост",
        "view_btn": "Открыть",
        "invite_btn": "Присоединиться",
        "invite_offer": "Я отправил тебе инвайт в нашу команду.",
        "invite_claimed": "Твой инвайт в {name}. Нажми «Присоединиться» и войди.",
        "invite_not_yours": (
            "Эта кнопка «Присоединиться» для другого участника группы, так что войти через неё не получится. "
            "Чтобы получить свою, отметь меня в группе."
        ),
        "invite_gone": "Этот инвайт уже недействителен: срок истёк или им уже воспользовались.",
        "connect_offer": "Привяжи Telegram к Viewfy, чтобы продолжить.",
        "thread_btn": "Открыть тред",
        "open_btn": "Открыть",
        "copy_btn": "Скопировать",
        "copy_open_btn": "Скопировать и открыть",
        "post_link": "Открыть пост",
        "approve_btn": "В очередь",
        "reject_btn": "Пропустить",
        "skip_late": "Этот драфт уже обработан, так что пропускать нечего.",
        "skip_failed": "Не удалось подтвердить пропуск, драфт может ещё ждать. Ответь на его карточку «пропусти», и я попробую ещё раз.",
        "blog_approve_btn": "Подтвердить",
        "blog_reject_btn": "Отклонить",
        "link_approve_btn": "Подтвердить",
        "details_btn": "Подробнее",
        "link_quote_head": "{domain} для {product}",
        "link_quote_direct": "Цена от издателя. Подтвердить = заказать.",
        "link_quote_market": "Через {market}: дешевле, чем напрямую. Подтвердить = заказать.",
        "link_quote_cheaper": "на {pct}% дешевле, чем на {market}",
        "link_state_ordered": "Заказано ✓ · Viewfy размещает.",
        "link_state_skipped": "Пропущено ✕",
        "link_state_paid": "Оплачено ✓ · ждём публикацию.",
        "link_state_live": "Опубликовано ✓",
        "review_drafts_btn": "Посмотреть драфты",
        "tap_below": "👇",
        "prepare_fail": (
            "Не удалось создать ссылку. Попробуй ещё раз через минуту."
        ),
        "not_linked": (
            "Telegram ещё не привязан к Viewfy.\n\n"
            "Нажми «Подключить Viewfy» ниже и попробуй снова."
        ),
        "not_linked_nostart": (
            "Telegram ещё не привязан к Viewfy. "
            "Отправь /start и нажми «Подключить Viewfy»."
        ),
        "tool_payload_too_large": (
            "Все полные имейлы разом не влезают в одно сообщение. "
            "Назови один сайт (типа smash.vc) — скину тот драфт."
        ),
        "wake_hint": (
            "В группах я отвечаю только когда ко мне обращаются: тегни "
            "@viewfy_ai_bot, ответь на моё сообщение или напиши «вюфай»."
        ),
    },
}
