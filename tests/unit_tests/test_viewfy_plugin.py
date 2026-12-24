"""The Viewfy plugin (docker/data/plugins/viewfy__viewfy-agent): how a founder's products reach the chat model.

On 2026-10-23 Mike's DM could not find Viewfy, his 41st product: the DM's prompt named eight products as if they
were all, and a product list over the tool-result budget kept 1,500 characters of its summary.
"""

import json
import sys
import uuid
from pathlib import Path

import pytest
import yaml

PLUGIN = Path(__file__).resolve().parents[2] / 'docker/data/plugins/viewfy__viewfy-agent'
MODULES = ('main', 'tool_call', 'cta', 'i18n', 'voice', 'outbox')
VIEWFY = {'name': 'Viewfy | He gets you users while you ship', 'domain': 'viewfy.ai'}


@pytest.fixture
def plugin(monkeypatch):
    """The plugin's own modules, imported from its directory, and gone again after the test."""
    monkeypatch.syspath_prepend(str(PLUGIN))
    for name in MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    import main
    import tool_call

    yield main, tool_call
    for name in MODULES:
        sys.modules.pop(name, None)


def _rows(n: int) -> list[dict]:
    """A founder's products as Viewfy lists them (core/agent/tools.py, products): newest first, page-title names."""
    rows = [
        {'id': str(uuid.uuid4()), 'name': f'Product {i} | A tagline as long as a page title', 'domain': f'product{i}.com'}
        for i in range(n - 1)
    ]
    return rows + [{'id': str(uuid.uuid4()), **VIEWFY}]


def _answer(rows: list[dict]) -> dict:
    """The products tool's answer, its summary worded as core/agent/summarize.py products_list words it."""
    named = '; '.join(f'{r["name"]} ({r["domain"]})' for r in rows)
    return {'summary': f'{len(rows)} product(s): {named}', 'data': {'products': rows}}


def test_a_product_list_too_long_for_one_reply_keeps_every_name(plugin):
    _, tool_call = plugin
    out, oversized = tool_call._fit_tool_json('products', _answer(_rows(41)))
    assert oversized and len(tool_call._dumps(out)) <= tool_call.TOOL_JSON_MAX
    assert 'Viewfy | He gets you users while you ship (viewfy.ai)' in out['summary']
    assert 'Product 0 | ' in out['summary'] and 'error' not in out


def test_a_product_list_that_fits_goes_through_whole(plugin):
    _, tool_call = plugin
    small = _answer(_rows(3))
    assert tool_call._fit_tool_json('products', small) == (small, False)


def _scout(n_channels: int, n_profiles: int, active: int = 1) -> dict:
    """The scout tool's get as core/agent/tools.py answers it: every channel with its whole brief."""
    channels = [
        {
            'channel': f'ch{i}', 'label': f'Channel {i}', 'active': i < active, 'auto': False, 'daily_cap': 3,
            'standing': 'unknown', 'standing_line': 'line ' * 20, 'post_access': 'none', 'prompt': 'brief ' * 1200,
        }
        for i in range(n_channels)
    ]
    watch = [f'https://www.linkedin.com/in/person-number-{i}/' for i in range(n_profiles)]
    return {
        'summary': f'{n_channels} channels; watching {n_profiles} LinkedIn profiles',
        'data': {
            'channels': channels, 'hunt': 'Alex comments on pricing. ' * 50, 'skip_authors': [],
            'telegram_venues': [], 'linkedin_watch': watch, 'quora_hours': None,
        },
    }


def test_a_scout_get_over_the_budget_keeps_the_whole_watch_list(plugin):
    """Competera, 2026-11-12: 21 channels with briefs answered about 100,000 characters, and asked for "перші 5
    профайлів" the bot had no list to show."""
    _, tool_call = plugin
    out, oversized = tool_call._fit_tool_json('scout', _scout(21, 21))
    assert oversized and len(tool_call._dumps(out)) <= tool_call.TOOL_JSON_MAX
    data = out['data']
    assert data['linkedin_watch'] == _scout(21, 21)['data']['linkedin_watch']
    assert 'linkedin_watch_total' not in data and 'error' not in out
    assert data['hunt'].startswith('Alex comments on pricing.')
    assert all('prompt' not in c and 'standing_line' not in c for c in data['channels'])
    assert len(data['channels']) == 21 and data['briefs_left_out'] and 'channels_off_left_out' not in data


def test_a_scout_get_keeps_every_channel_when_only_the_briefs_were_too_long(plugin):
    _, tool_call = plugin
    out, oversized = tool_call._fit_tool_json('scout', _scout(4, 3, active=2))
    assert oversized and len(tool_call._dumps(out)) <= tool_call.TOOL_JSON_MAX
    assert [c['channel'] for c in out['data']['channels']] == ['ch0', 'ch1', 'ch2', 'ch3']
    assert out['data']['briefs_left_out'] and 'channels_off_left_out' not in out['data']


def test_a_watch_list_too_long_for_one_reply_keeps_its_head_and_its_total(plugin):
    _, tool_call = plugin
    watched = {'summary': 'Added 1', 'data': {'added': ['x'], 'linkedin_watch': _scout(0, 150)['data']['linkedin_watch']}}
    for answer in (_scout(21, 150), watched):
        out, oversized = tool_call._fit_tool_json('scout', answer)
        assert oversized and len(tool_call._dumps(out)) <= tool_call.TOOL_JSON_MAX
        shown = out['data']['linkedin_watch']
        assert out['data']['linkedin_watch_total'] == 150
        if 'channels' in answer['data']:
            # The switched-off channels went first; the one that is on stays, and so does a hunt brief this short.
            assert [c['channel'] for c in out['data']['channels']] == ['ch0']
            assert out['data']['channels_off_left_out'] == 20
            assert out['data']['hunt'] == answer['data']['hunt'] and 'left_out' not in out['data']
        assert 0 < len(shown) < 150 and shown == answer['data']['linkedin_watch'][: len(shown)]
        # The model is told the list is a head, so it never passes it off as the whole list.
        assert out['summary'].startswith(answer['summary'])
        assert f'first {len(shown)} of the 150 watched profiles' in out['summary']
        # The head is as long as fits: one more profile would not.
        more = dict(out['data'], linkedin_watch=answer['data']['linkedin_watch'][: len(shown) + 1])
        assert len(tool_call._dumps({**out, 'data': more})) > tool_call.TOOL_JSON_MAX


def test_a_long_hunt_brief_never_costs_the_watched_profiles(plugin):
    """The hunt brief has no length cap and grows a paragraph per lane. On Competera's answer a brief of 5,300
    characters left the list three profiles, 5,450 an empty list, and 5,500 the generic cut with no list at all."""
    _, tool_call = plugin
    for n in (21, 150):
        for size in range(0, 12001, 250):
            answer = _scout(21, n)
            answer['data']['hunt'] = 'h' * size
            out, _ = tool_call._fit_tool_json('scout', answer)
            data, watch = out['data'], answer['data']['linkedin_watch']
            assert len(tool_call._dumps(out)) <= tool_call.TOOL_JSON_MAX
            shown = data['linkedin_watch']
            assert shown == watch[: len(shown)]
            if n == 21:
                assert shown == watch and 'linkedin_watch_total' not in data
            else:
                assert len(shown) >= 5 and data['linkedin_watch_total'] == 150
            # The hunt brief is there whole or named as left out; an empty field is not named.
            assert data.get('hunt') == answer['data']['hunt'] or 'hunt' in data['left_out']
            assert 'skip_authors' not in data.get('left_out', [])
            assert data['briefs_left_out'] and 'ch0' in [c['channel'] for c in data['channels']]


def test_the_rest_gives_way_when_it_leaves_the_list_no_room(plugin):
    """Every channel on and a summary naming fifty blogs leave no room for one profile beside a hunt brief under half
    the reply, so the rest goes instead of the list."""
    _, tool_call = plugin
    answer = _scout(21, 150, active=21)
    answer['summary'] += '; blogs ' + ', '.join(f'blog{i}.example.com' for i in range(50))
    answer['data']['hunt'] = 'h' * 2900
    out, _ = tool_call._fit_tool_json('scout', answer)
    assert len(tool_call._dumps(out)) <= tool_call.TOOL_JSON_MAX
    data = out['data']
    assert len(data['linkedin_watch']) >= 5 and data['linkedin_watch_total'] == 150
    assert data['left_out'] == ['hunt'] and len(data['channels']) == 21


def test_a_cut_scout_answer_keeps_the_count_of_everyone_followed(plugin):
    """The backend counts the target accounts list beside the watch list. When the rest of the answer is left out
    to fit, those two counts stay, or the only number left is the watch list's own size."""
    _, tool_call = plugin
    answer = _scout(21, 150, active=21)
    answer['summary'] += '; blogs ' + ', '.join(f'blog{i}.example.com' for i in range(50))
    answer['data'].update(hunt='h' * 2900, linkedin_targets=5262, linkedin_following=5412)
    out, _ = tool_call._fit_tool_json('scout', answer)
    assert len(tool_call._dumps(out)) <= tool_call.TOOL_JSON_MAX
    data = out['data']
    assert data['left_out'] == ['hunt'] and data['linkedin_watch_total'] == 150
    assert data['linkedin_targets'] == 5262 and data['linkedin_following'] == 5412


def test_a_cut_scout_answer_with_no_watch_list_keeps_its_channels_and_the_count_of_everyone_followed(plugin):
    """A product can follow its target accounts list alone. With an empty watch list the generic cut dropped every
    channel and the count from data, and kept the summary's first 1,500 characters, where the count comes last."""
    _, tool_call = plugin
    answer = _scout(21, 0, active=21)
    skipped = [f'author{i}' for i in range(150)]
    answer['summary'] = (
        f'21 channels; full_access for none; hunt brief set; skip @{", @".join(skipped)}; '
        'following 5,261 LinkedIn profiles in all: 0 on the watch list and 5,261 on the target accounts list'
    )
    answer['data'].update(hunt='h' * 6000, skip_authors=skipped, linkedin_targets=5261, linkedin_following=5261)
    out, _ = tool_call._fit_tool_json('scout', answer)
    assert len(tool_call._dumps(out)) <= tool_call.TOOL_JSON_MAX and 'error' not in out
    assert out['summary'] == answer['summary']
    data = out['data']
    assert data['linkedin_following'] == 5261 and data['linkedin_targets'] == 5261 and data['linkedin_watch'] == []
    assert data['left_out'] == ['hunt', 'skip_authors'] and len(data['channels']) == 21


def test_the_scout_prompt_the_model_reads_says_to_count_everyone_followed():
    """LangBot hands the model a tool's spec.llm_prompt as its description (provider/tools/loaders/plugin.py);
    metadata.description, where the backend's registry says to count both LinkedIn lists, only reaches the UI.
    On 2026-11-30 the bot told Competera "following 20" with 5,262 more on the target accounts list."""
    manifest = yaml.safe_load((PLUGIN / 'components/tools/scout.yaml').read_text())
    prompt = ' '.join(manifest['spec']['llm_prompt'].split())
    assert 'give the linkedin_following number' in prompt
    assert "never the watch list's size or linkedin_watch_total alone" in prompt


def test_a_scout_answer_that_fits_goes_through_whole(plugin):
    _, tool_call = plugin
    small = {'summary': 'Added 1', 'data': {'added': ['x'], 'linkedin_watch': ['a', 'b']}}
    assert tool_call._fit_tool_json('scout', small) == (small, False)


async def test_a_dm_prompt_naming_some_products_says_there_are_more(plugin):
    main, _ = plugin

    class Founder:
        async def products_of(self, telegram_user_id):
            return _rows(41)

    line = await main.ViewfyAgentPlugin.product_anchor(Founder(), '1')
    assert 'Product 0 (product0.com)' in line and 'and 33 more.' in line
    assert 'Pass the name or domain as product_id' in line


def test_a_manual_launch_comes_with_its_ads_manager_button_and_other_ads_links_do_not(plugin):
    import cta

    url = 'https://adsmanager.facebook.com/adsmanager/manage/campaigns?act=1&selected_campaign_ids=2'
    launch = {'data': {'launched': False, 'needs': 'manual', 'ads_manager': url, 'button_url': url}}
    assert cta.cta_from_tool('ads', launch) == ('ads', url)
    # A created campaign or a status read carries its link too, but asks nothing of the user yet.
    assert cta.cta_from_tool('ads', {'data': {'ads_manager': url, 'url': url}}) is None
    assert cta.label_for_tool('ads', launch['data'], 'en') == 'Open in Ads Manager'


class _Telegram:
    """The plugin as _send_tool_cta uses it: Telegram's answer to sendMessage, and what was sent."""

    bot_token = 'token'

    def __init__(self, ok: bool):
        self.ok, self.sent = ok, []

    def lang_for(self, telegram_user_id):
        return 'en'

    async def _tg(self, method, body):
        self.sent.append(body)
        return {'ok': self.ok}

    async def ingest(self, **kwargs):
        pass


async def test_a_manual_launch_sends_its_button_and_hands_the_model_no_link_to_paste(plugin):
    """The tool's summary (core/agent/tools.py, _ads_launch) has the model write the link in words. Once the button
    is out, a link in the reply would come back as a second button, so the model reads the answer without it."""
    _, tool_call = plugin
    url = 'https://adsmanager.facebook.com/adsmanager/manage/campaigns?act=1&selected_campaign_ids=2'
    raw = json.dumps({
        'summary': (
            'Launches are manual for this product, so a person switches Navi on with one toggle in Ads Manager. '
            f'Reply with that as the one action, the link in words: [Switch it on in Ads Manager]({url})'
        ),
        'data': {'launched': False, 'needs': 'manual', 'name': 'Navi', 'ads_manager': url, 'button_url': url},
    })

    chat = _Telegram(ok=True)
    out = json.loads(await tool_call._send_tool_cta(chat, 'ads', raw, '42', '7'))
    (sent,) = chat.sent
    assert sent['reply_markup'] == {'inline_keyboard': [[{'text': 'Open in Ads Manager', 'url': url, 'style': 'primary'}]]}
    assert sent['text'] == 'Launches are manual here: switch Navi on in Ads Manager with the button below.'
    assert url not in out['summary'] and 'link in words' not in out['summary']
    assert 'switches Navi on. Button sent in Telegram (Open in Ads Manager)' in out['summary']
    assert out['data']['button_sent'] is True

    # Telegram refused the button: the answer stays as the tool gave it, link and all, for the model to write.
    assert await tool_call._send_tool_cta(_Telegram(ok=False), 'ads', raw, '42', '7') == raw


# A speaker's Join button in a group is t.me/<bot>?start=inv_<token>, so anyone in the group can tap it. The DM
# claim sends the sign-in link only when Viewfy says the tapper is the speaker it was minted for (2026-10-26).

SIGNIN = 'https://api.viewfy.ai/api/telegram/agent/invite?c=claim'
CONNECT = 'https://api.viewfy.ai/api/telegram/agent/connect?t=own'


class _Viewfy:
    """The plugin as the invite DM uses it: Viewfy's answer to the claim, and what went out."""

    bot_token = 'token'

    def __init__(self, answer: dict):
        self.answer, self.asked, self.sent, self.ingested, self.connect_offers = answer, [], [], [], []

    def lang_for(self, telegram_user_id):
        return 'en'

    def remember_lang(self, telegram_user_id, lang):
        return lang

    def turn_start(self, chat_id):
        pass

    def set_quote(self, chat_id, quote):
        pass

    async def _request(self, method, path, *, body=None, **kwargs):
        self.asked.append((method, path, body))
        return dict(self.answer)

    async def claim_product_invite(self, telegram_user_id, token, lang=None):
        import main

        return await main.ViewfyAgentPlugin.claim_product_invite(self, telegram_user_id, token, lang)

    async def send_connect_message(self, chat_id, text, url=None, **kwargs):
        self.sent.append((chat_id, text, url, kwargs.get('button_key')))
        return True

    async def start_reply(self, telegram_user_id, lang=None):
        """The tapper's own Connect offer, which /start without an invite gets."""
        self.connect_offers.append(telegram_user_id)
        return 'Link Telegram to Viewfy to continue.', CONNECT

    async def me(self, telegram_user_id):
        return {'linked': False}

    async def ingest(self, **kwargs):
        self.ingested.append(kwargs)


class _Context:
    def __init__(self, text: str, sender: str, chat: str):
        from langbot_plugin.api.entities.builtin.platform import message as platform_message

        chain = platform_message.MessageChain([platform_message.Plain(text=text)])
        self.event = type('Event', (), {'message_chain': chain, 'sender_id': sender, 'launcher_id': chat})()
        self.stopped = False

    def prevent_default(self):
        self.stopped = True

    def prevent_postorder(self):
        pass

    async def reply(self, chain):
        raise AssertionError('the button went out; no plain reply')


def _ingest_module(monkeypatch):
    import importlib.util

    monkeypatch.syspath_prepend(str(PLUGIN))
    spec = importlib.util.spec_from_file_location('viewfy_ingest', PLUGIN / 'components/events/ingest.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_the_invite_claim_hands_the_sign_in_link_to_the_speaker_only(plugin):
    main, _ = plugin
    claim = main.ViewfyAgentPlugin.claim_product_invite

    ok = _Viewfy({'url': SIGNIN, 'product_name': 'DMarket'})
    assert await claim(ok, '777', 'speakerTOKEN', 'en') == ("Here's your invite to DMarket. Tap Join and sign in.", SIGNIN)
    assert ok.asked == [
        ('POST', '/api/telegram/agent/product_invite/claim', {'token': 'speakerTOKEN', 'telegram_user_id': '777'})
    ]
    # A product named after its page title reads by its short name, as the DM's product anchor does.
    titled = _Viewfy({'url': SIGNIN, 'product_name': 'DMarket | Buy and sell CS2 skins', 'product_domain': 'dmarket.com'})
    text, _ = await claim(titled, '777', 'speakerTOKEN', 'ru')
    assert text == 'Твой инвайт в DMarket (dmarket.com). Нажми «Присоединиться» и войди.'

    text, url = await claim(_Viewfy({'_http_status': 403, 'detail': 'invite is for another Telegram user'}), '888', 'speakerTOKEN', 'en')
    assert url is None and text.startswith('This Join button is for another member of the group')
    text, url = await claim(_Viewfy({'_http_status': 410, 'detail': 'invite expired or already used'}), '777', 'speakerTOKEN', 'ua')
    assert url is None and text == 'Цей інвайт уже недійсний: термін минув або ним уже скористались.'
    # A dropped connection is neither a refusal nor an expiry.
    text, url = await claim(_Viewfy({'_http_status': 0, 'detail': 'timed out'}), '777', 'speakerTOKEN', 'en')
    assert url is None and text == "Couldn't create that link. Try again in a minute."


async def test_a_tap_on_someone_elses_join_button_gets_a_refusal_and_no_sign_in(plugin, monkeypatch):
    ingest = _ingest_module(monkeypatch)
    viewfy = _Viewfy({'_http_status': 403, 'detail': 'invite is for another Telegram user'})
    ctx = _Context('/start inv_speakerTOKEN', sender='888', chat='888')

    await ingest._handle_inbound(viewfy, ctx, event_name='PersonMessageReceived', is_group=False)

    assert viewfy.asked[0][2] == {'token': 'speakerTOKEN', 'telegram_user_id': '888'}
    ((chat, text, url, _),) = viewfy.sent
    assert (chat, url) == ('888', None) and 'another member of the group' in text
    assert ctx.stopped and viewfy.connect_offers == []
    assert viewfy.ingested[-1]['meta']['kind'] == 'product_invite_signin'


async def test_the_speakers_tap_gets_the_join_button_in_the_dm(plugin, monkeypatch):
    ingest = _ingest_module(monkeypatch)
    viewfy = _Viewfy({'url': SIGNIN, 'product_name': 'DMarket'})
    ctx = _Context('/start inv_speakerTOKEN', sender='777', chat='777')

    await ingest._handle_inbound(viewfy, ctx, event_name='PersonMessageReceived', is_group=False)

    assert viewfy.sent == [('777', "Here's your invite to DMarket. Tap Join and sign in.", SIGNIN, 'invite_btn')]
    assert viewfy.connect_offers == []


async def test_an_invite_start_typed_in_a_group_never_puts_a_sign_in_link_there(plugin, monkeypatch):
    """Telegram opens t.me/<bot>?start= in the DM. Typed into the group, a claim would post the speaker's own sign-in
    link where anyone can tap it, so in a group /start stays the sender's Connect offer."""
    ingest = _ingest_module(monkeypatch)
    viewfy = _Viewfy({'url': SIGNIN, 'product_name': 'DMarket'})
    ctx = _Context('/start inv_speakerTOKEN', sender='777', chat='-1001')

    await ingest._handle_inbound(viewfy, ctx, event_name='GroupMessageReceived', is_group=True)

    assert [path for _, path, _ in viewfy.asked if path.endswith('/product_invite/claim')] == []
    assert viewfy.connect_offers == ['777']
    assert [url for _, _, url, _ in viewfy.sent] == [CONNECT]


# Scout cards (2026-11-14): a draft has Skip and one Copy and open button, and every card names its thread as a text
# link.

POST = 'https://www.linkedin.com/feed/update/urn:li:activity:7394/?a=(1)&b=2'
HOP = 'https://api.viewfy.ai/co/0b0e9a0e-6a5f-4c57-9d0e-2f3f6a1f8f11'
# The post as the card's last line in MarkdownV2; the closing bracket in the url is escaped.
MD_LINK = '\n\n[Відкрити допис](https://www.linkedin.com/feed/update/urn:li:activity:7394/?a=(1\\)&b=2)'


def _scout_card(**over) -> dict:
    card = {
        'outcome': 'draft',
        'needs_approval': True,
        'approve_with': 'scout_approve',
        'action_id': '0b0e9a0e-6a5f-4c57-9d0e-2f3f6a1f8f11',
        'draft_text': 'Listening while speaking is the hard part!',
        'target_url': POST,
        'copy_open_url': HOP,
    }
    return {**card, **over}


def _buttons(markup) -> list[dict]:
    assert len(markup['inline_keyboard']) == 1, 'a scout card has one row of buttons'
    return markup['inline_keyboard'][0]


@pytest.mark.parametrize(
    'lang,label', [('ua', 'Скопіювати і відкрити'), ('en', 'Copy and open'), ('ru', 'Скопировать и открыть')]
)
def test_a_scout_draft_card_has_skip_and_one_copy_and_open_button(plugin, lang, label):
    import outbox

    skip, go = _buttons(outbox._build_markup(_scout_card(), lang, kind='scout_report'))
    assert skip['callback_data'] == 'vf:reject:0b0e9a0e-6a5f-4c57-9d0e-2f3f6a1f8f11'
    assert go['text'] == label and go['url'] == HOP
    assert 'copy_text' not in go, 'a Telegram button is a link or a copy, never both'


@pytest.mark.parametrize('hop', [None, '', 'http://localhost:9000/co/1'])
def test_a_card_without_the_copy_and_open_page_keeps_copy_and_open_thread(plugin, hop):
    """Cards queued before the page existed, and a link Telegram would drop, still copy and open."""
    import outbox

    skip, copy, thread = _buttons(outbox._build_markup(_scout_card(copy_open_url=hop), 'ua', kind='scout_report'))
    assert copy['text'] == 'Скопіювати' and copy['copy_text'] == {'text': 'Listening while speaking is the hard part!'}
    assert thread['text'] == 'Відкрити тред' and thread['url'] == POST


def test_a_card_with_no_draft_has_nothing_to_copy(plugin):
    import outbox

    skip, thread = _buttons(outbox._build_markup(_scout_card(draft_text=''), 'en', kind='scout_report'))
    assert thread['url'] == POST and thread['text'] == 'Open thread'


class _Bot:
    """The plugin as deliver() needs it; Telegram refuses the parse modes in `refuse` (None is plain text)."""

    bot_token = 't'
    bot_uuid = 'b'
    llm_model_uuid = 'm'

    def __init__(self, refuse=(), edit_gone=False):
        self.refuse, self.edit_gone = refuse, edit_gone
        self.sent: list[dict] = []
        self.ingested: list[dict] = []
        self.fallback: list[str] = []

    def lang_for(self, uid):
        return 'ua'

    async def _tg(self, method, body):
        self.sent.append({'method': method, **body})
        if method == 'editMessageText' and self.edit_gone:
            return {'ok': False, 'description': 'Bad Request: message to edit not found'}
        if body.get('parse_mode') in self.refuse:
            return {'ok': False, 'description': "Bad Request: can't parse entities"}
        return {'ok': True, 'result': {'message_id': 7}}

    async def send_message(self, *, bot_uuid, target_type, target_id, message_chain):
        """LangBot's own send, which deliver() falls back to when the Bot API sends nothing."""
        self.fallback.append(''.join(part.text for part in message_chain))

    async def ingest(self, **kw):
        self.ingested.append(kw)


async def _deliver(monkeypatch, bot, payload, kind='scout_report'):
    import outbox

    async def intro(plugin, kind, payload, *, lang='en'):
        return 'Для LinkedIn готова чернетка. Дивись https://evil.example/x'

    monkeypatch.setattr(outbox, 'rewrite', intro)
    item = {'id': 1, 'kind': kind, 'payload': payload, 'telegram_user_id': '42', 'telegram_chat_id': '-5568064465'}
    await outbox.deliver(bot, item)
    return bot.sent[-1]


@pytest.mark.asyncio
async def test_a_scout_draft_card_names_the_post_as_a_text_link_under_the_draft(plugin, monkeypatch):
    sent = await _deliver(monkeypatch, _Bot(), _scout_card())
    assert sent['parse_mode'] == 'MarkdownV2'
    assert sent['text'].endswith('```' + MD_LINK), 'the link is the last line, under the fenced draft'
    assert 'evil.example' not in sent['text'], 'a link the model wrote never reaches the card'
    assert [b.get('url') for b in _buttons(sent['reply_markup'])] == [None, HOP]


@pytest.mark.asyncio
async def test_the_post_link_survives_telegram_refusing_a_parse_mode(plugin, monkeypatch):
    html_card = await _deliver(monkeypatch, _Bot(refuse=('MarkdownV2',)), _scout_card())
    assert html_card['parse_mode'] == 'HTML'
    assert html_card['text'].endswith(
        '<a href="https://www.linkedin.com/feed/update/urn:li:activity:7394/?a=(1)&amp;b=2">Відкрити допис</a>'
    )
    plain = await _deliver(monkeypatch, _Bot(refuse=('MarkdownV2', 'HTML')), _scout_card())
    assert 'parse_mode' not in plain and plain['text'].endswith(f'Відкрити допис: {POST}')


@pytest.mark.asyncio
async def test_a_long_draft_never_pushes_the_post_link_off_the_card(plugin, monkeypatch):
    sent = await _deliver(monkeypatch, _Bot(), _scout_card(draft_text='word ' * 1200))
    assert len(sent['text']) <= 4000
    assert sent['text'].endswith(MD_LINK)


@pytest.mark.asyncio
@pytest.mark.parametrize('outcome', ['queued', 'failed'])
async def test_an_auto_queued_or_failed_scout_card_names_the_post_too(plugin, monkeypatch, outcome):
    """Sergii's words are every message in the group, not only the cards that wait for a decision."""
    card = _scout_card(
        outcome=outcome, needs_approval=False, approve_with=None, draft_text='', copy_open_url=None, reason='x'
    )
    sent = await _deliver(monkeypatch, _Bot(), card)
    assert 'reply_markup' not in sent, 'a card that waits for nothing has no buttons'
    assert sent['text'].endswith(MD_LINK)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'kind,over',
    [
        ('scout_report', {'target_url': 'http://insecure.test/x'}),
        ('scout_report', {'target_url': ''}),
        ('link_report', {'approve_with': 'links', 'outcome': 'pitched'}),
        ('daily_digest', {'approve_with': None, 'outcome': 'morning', 'product_id': 'p'}),
    ],
)
async def test_only_a_scout_card_with_an_https_thread_gets_the_post_link(plugin, monkeypatch, kind, over):
    sent = await _deliver(monkeypatch, _Bot(), _scout_card(**over), kind=kind)
    assert 'Відкрити допис' not in sent['text']


@pytest.mark.asyncio
async def test_a_card_telegram_refuses_in_every_parse_mode_still_names_the_post(plugin, monkeypatch):
    """LangBot's own send carries no buttons, so the post link goes out in its text."""
    bot = _Bot(refuse=('MarkdownV2', 'HTML', None))
    await _deliver(monkeypatch, bot, _scout_card())
    (text,) = bot.fallback
    assert text.endswith(f'```\n\nВідкрити допис: {POST}')


@pytest.mark.asyncio
async def test_a_card_deleted_before_its_edit_is_sent_fresh_with_the_post_link(plugin):
    import outbox

    bot = _Bot(edit_gone=True)
    link = ('Відкрити допис', POST)
    mid = await outbox._send_formatted(bot, '-1', 'card', None, edit_of={'message_id': 5}, link=link)
    assert mid == 7 and [s['method'] for s in bot.sent] == ['editMessageText', 'sendMessage']
    assert 'message_id' not in bot.sent[-1]
    assert bot.sent[-1]['text'] == 'card' + MD_LINK


def test_the_post_link_escapes_what_each_parse_mode_needs(plugin):
    import cta

    md, htm, plain = cta.link_lines('Open (the) post.', 'https://x.test/a\\b)c?d=1&e="2"')
    # MarkdownV2: specials escaped in the label; only \ and ) inside the url's (...).
    assert md == '\n\n[Open \\(the\\) post\\.](https://x.test/a\\\\b\\)c?d=1&e="2")'
    assert htm == '\n\n<a href="https://x.test/a\\b)c?d=1&amp;e=&quot;2&quot;">Open (the) post.</a>'
    assert plain == '\n\nOpen (the) post.: https://x.test/a\\b)c?d=1&e="2"'


# A Skip tap (2026-12-24): applied in code. The model used to apply it, lost its own tool call from the history and
# told Competera's group that the draft may still be waiting.

DRAFT = '0b0e9a0e-6a5f-4c57-9d0e-2f3f6a1f8f11'
REJECTED = {'summary': 'LinkedIn draft rejected.', 'data': {'action': {'id': DRAFT, 'status': 'rejected'}}}
TIMEOUT = {'_http_status': 0, 'detail': 'timed out'}


def _refused(status: str) -> dict:
    """Viewfy's answer for a draft no longer waiting (app/routers/agent.py wraps the tool's result in detail)."""
    error = f'Action is {status}, not draft'
    return {'_http_status': 400, 'detail': {'summary': error, 'data': {'code': 'conflict'}, 'error': error}}


class _Skipper(_Viewfy):
    """Viewfy behind a Skip tap: one answer per call, and what the chat was sent."""

    def __init__(self, *answers, rows=(), sends=True):
        super().__init__({'items': list(rows)})
        self.answers, self.calls, self.messages, self.sends = list(answers), [], [], sends

    async def call_agent(self, tool, params, telegram_user_id, telegram_chat_id=None):
        self.calls.append((tool, params, telegram_user_id, telegram_chat_id))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer)

    async def _tg(self, method, body=None):
        self.messages.append(body['text'])
        return {'ok': self.sends}


async def _tap(monkeypatch, viewfy, action_id=DRAFT, chat='-1001'):
    ingest = _ingest_module(monkeypatch)
    ctx = _Context(f'reject action_id={action_id}', sender='777', chat=chat)
    await ingest._handle_inbound(
        viewfy, ctx, event_name='GroupMessageReceived' if chat.startswith('-') else 'PersonMessageReceived',
        is_group=chat.startswith('-'),
    )
    return ctx


@pytest.mark.parametrize('chat', ['-1001', '777'])
async def test_a_skip_tap_rejects_the_draft_without_the_model_or_a_message(plugin, monkeypatch, chat):
    viewfy = _Skipper(REJECTED)
    ctx = await _tap(monkeypatch, viewfy, chat=chat)
    assert ctx.stopped and viewfy.messages == []
    assert viewfy.calls == [('scout_approve', {'action_id': DRAFT, 'decision': 'reject'}, '777', chat)]
    (row,) = viewfy.ingested
    assert row['direction'] == 'in' and row['meta']['skipped'] is True and row['meta']['kind'] == 'skip_tap'


async def test_several_skips_in_a_row_each_reject_their_own_draft_in_silence(plugin, monkeypatch):
    ids = [str(uuid.uuid4()) for _ in range(7)]
    viewfy = _Skipper(*[REJECTED] * 7)
    for i in ids:
        assert (await _tap(monkeypatch, viewfy, i)).stopped
    assert [c[1]['action_id'] for c in viewfy.calls] == ids
    assert viewfy.messages == [] and all(r['meta']['skipped'] for r in viewfy.ingested)


async def test_a_skip_whose_answer_was_lost_is_asked_once_more(plugin, monkeypatch):
    viewfy = _Skipper(TIMEOUT, _refused('rejected'))
    await _tap(monkeypatch, viewfy)
    assert len(viewfy.calls) == 2 and viewfy.messages == [] and viewfy.ingested[0]['meta']['skipped']


@pytest.mark.parametrize(
    'answers, result, start',
    [
        ((_refused('posted'),), 'late', 'That draft was already handled'),
        ((TIMEOUT, TIMEOUT), 'failed', "I couldn't confirm that skip"),
        (({'_http_status': 502, 'detail': 'bad gateway'},) * 2, 'failed', "I couldn't confirm that skip"),
        (({'_http_status': 404, 'detail': {'data': {'code': 'not_found'}}},), 'failed', "I couldn't confirm that skip"),
        (({'summary': 'Join-product button already sent.', 'data': {'button_sent': True}},), 'failed', "I couldn't confirm"),
        ((RuntimeError('boom'),), 'failed', "I couldn't confirm that skip"),
    ],
)
async def test_a_skip_that_did_not_happen_is_said_in_the_chat(plugin, monkeypatch, answers, result, start):
    viewfy = _Skipper(*answers)
    ctx = await _tap(monkeypatch, viewfy)
    assert ctx.stopped and viewfy.answers == []
    (text,) = viewfy.messages
    assert text.startswith(start)
    tap, said = viewfy.ingested
    assert tap['meta']['skipped'] is False and tap['meta']['result'] == result and said['text'] == text


async def test_an_approve_tap_and_a_typed_message_still_reach_the_model(plugin, monkeypatch):
    ingest = _ingest_module(monkeypatch)
    for text in (f'approve action_id={DRAFT}', 'reject the second one', f'reject action_id={DRAFT} please'):
        viewfy, ctx = _Skipper(), _Context(text, sender='777', chat='777')
        await ingest._handle_inbound(viewfy, ctx, event_name='PersonMessageReceived', is_group=False)
        assert not ctx.stopped and viewfy.calls == [], text


async def test_the_group_context_never_hands_the_model_a_skip_tap_to_run_again(plugin, monkeypatch):
    ingest = _ingest_module(monkeypatch)
    tap = f'reject action_id={DRAFT}'
    rows = [
        {'direction': 'in', 'text': tap, 'sender_name': 'Alex', 'meta': {'event': 'GroupMessageReceived'}},
        {'direction': 'in', 'text': tap, 'sender_name': 'Alex', 'meta': {'kind': 'skip_tap', 'skipped': True}},
        {'direction': 'in', 'text': tap, 'sender_name': 'Alex', 'meta': {'kind': 'skip_tap', 'skipped': False}},
        {'direction': 'in', 'text': 'any news on the drafts?', 'sender_name': 'Mary', 'meta': {}},
    ]
    block = await ingest._group_context_block(_Skipper(rows=rows), '-1001', 'hey')
    assert 'action_id' not in block and block.count('[Alex]') == 1
    assert '[Alex]: (tapped Skip on a draft card; that draft is skipped, nothing to do)' in block
    assert '[Mary]: any news on the drafts?' in block
