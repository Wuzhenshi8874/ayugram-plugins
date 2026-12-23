"""Comprehensive unit, AST hygiene, and real-HTTP integration tests for Translator.plugin."""

from __future__ import annotations

import ast
import importlib.machinery
import importlib.util
import json
import os
import py_compile
import re
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

for _candidate in (
    "/opt/pipx/venvs/poetry/lib/python3.12/site-packages",
    "/opt/pipx/venvs/check-jsonschema/lib/python3.12/site-packages",
):
    if os.path.isdir(_candidate) and _candidate not in sys.path:
        sys.path.insert(0, _candidate)

PLUGIN_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "plugins",
    "translator",
    "Translator.plugin",
)


# ----------------------------------------------------------------------
# Lightweight exteraGram / Android / Chaquopy SDK stubs for isolated tests
# ----------------------------------------------------------------------


class _StubBulletin:
    infos: List[str] = []
    errors: List[str] = []

    @classmethod
    def reset(cls) -> None:
        cls.infos.clear()
        cls.errors.clear()

    @classmethod
    def show_info(cls, msg: str) -> None:
        cls.infos.append(str(msg))

    @classmethod
    def show_error(cls, msg: str) -> None:
        cls.errors.append(str(msg))


class _StubSettingItem:
    def __init__(self, kind: str, **kwargs: Any) -> None:
        self.kind = kind
        self.kwargs = kwargs
        for k, v in kwargs.items():
            setattr(self, k, v)


class _StubHookStrategy:
    CANCEL = "CANCEL"
    DEFAULT = "DEFAULT"


class _StubHookResult:
    def __init__(self, strategy: str = _StubHookStrategy.DEFAULT) -> None:
        self.strategy = strategy


class _StubMethodHook:
    pass


class _StubMenuItemType:
    MESSAGE_CONTEXT_MENU = "MESSAGE_CONTEXT_MENU"
    CHAT_ACTION_MENU = "CHAT_ACTION_MENU"


class _StubMenuItemData:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs


class _StubBasePlugin:
    def __init__(self) -> None:
        self._settings: Dict[str, Any] = {}
        self.reload_calls = 0
        self.menu_items: List[Any] = []
        self.hooks: List[Tuple[Any, Any]] = []
        self.send_hook_added = False

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self._settings.get(key, default)

    def set_setting(self, key: str, value: Any, reload_settings: bool = False) -> None:
        self._settings[key] = value
        if reload_settings:
            self.reload_calls += 1

    def reload_settings(self) -> None:
        self.reload_calls += 1

    def hook_method(self, method: Any, hook: Any) -> Any:
        handle = (method, hook)
        self.hooks.append(handle)
        return handle

    def unhook_method(self, handle: Any) -> None:
        if handle in self.hooks:
            self.hooks.remove(handle)

    def add_menu_item(self, item: Any) -> None:
        self.menu_items.append(item)

    def add_on_send_message_hook(self) -> None:
        self.send_hook_added = True


class _FakeJBoolean:
    TYPE = "boolean"

    def __init__(self, value: Any) -> None:
        self._v = bool(value)

    def booleanValue(self) -> bool:
        return self._v

    def __bool__(self) -> bool:
        return self._v


class _FakeJInteger:
    TYPE = "int"

    def __init__(self, value: int) -> None:
        self._v = int(value)

    def __int__(self) -> int:
        return self._v


class _FakeArrayList(list):
    def add(self, item: Any) -> None:
        self.append(item)

    def size(self) -> int:
        return len(self)

    def get(self, idx: int) -> Any:
        return self[idx]


class _FakeJavaMethod:
    def __init__(self, owner: str, name: str) -> None:
        self.owner = owner
        self.name = name

    def setAccessible(self, _flag: bool) -> None:
        pass

    def invoke(self, _target: Any, *_args: Any) -> None:
        pass


class _FakeJavaClassMeta:
    def __init__(self, name: str) -> None:
        self._name = name

    def getDeclaredMethod(self, name: str, *_types: Any) -> _FakeJavaMethod:
        return _FakeJavaMethod(self._name, name)


class _FakeTLTextWithEntities:
    def __init__(self) -> None:
        self.text = ""
        self.entities = _FakeArrayList()


class _FakeTLTranslateResult:
    def __init__(self) -> None:
        self.result = _FakeArrayList()


class _FakeNotificationCenterInstance:
    def __init__(self) -> None:
        self.events: List[Tuple[Any, Any]] = []

    def postNotificationName(self, event: Any, msg: Any) -> None:
        self.events.append((event, msg))


class _FakeNotificationCenter:
    messageTranslating = "messageTranslating"
    messageTranslated = "messageTranslated"
    _instance = _FakeNotificationCenterInstance()

    @classmethod
    def getInstance(cls, _account: int) -> _FakeNotificationCenterInstance:
        return cls._instance


class _FakeTLRPC:
    TL_textWithEntities = _FakeTLTextWithEntities
    TL_messages_translateResult = _FakeTLTranslateResult


class _FakeMessageObjectClass:
    TYPE_TEXT = 0
    TYPE_PHOTO = 1
    TYPE_VIDEO = 3
    TYPE_FILE = 9
    TYPE_MUSIC = 14
    TYPE_VOICE = 2
    TYPE_ROUND_VIDEO = 5
    TYPE_EMOJIS = 15
    TYPE_GIF = 8

    @classmethod
    def getClass(cls) -> _FakeJavaClassMeta:
        return _FakeJavaClassMeta("MessageObject")


class _FakeGenericJClass:
    def __init__(self, name: str) -> None:
        self._name = name
        self.TYPE = name

    def getClass(self) -> _FakeJavaClassMeta:
        return _FakeJavaClassMeta(self._name)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        if self._name == "java.lang.String" and args:
            return str(args[0])
        return self


class _FakeJSystem:
    @staticmethod
    def identityHashCode(obj: Any) -> int:
        return id(obj)


class _FakeAlertDialogBuilder:
    shown: List["_FakeAlertDialogBuilder"] = []

    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx
        self.title = ""
        self.message = ""
        self.items: List[str] = []
        self.item_cb = None
        self.pos_cb = None
        self.neu_cb = None

    def set_title(self, title: str) -> None:
        self.title = title

    def set_message(self, msg: str) -> None:
        self.message = msg

    def set_view(self, view: Any) -> None:
        self.view = view

    def set_items(self, items: List[str], cb: Any) -> None:
        self.items = items
        self.item_cb = cb

    def set_positive_button(self, _label: str, cb: Any = None) -> None:
        self.pos_cb = cb

    def set_neutral_button(self, _label: str, cb: Any = None) -> None:
        self.neu_cb = cb

    def set_negative_button(self, _label: str, cb: Any = None) -> None:
        self.neg_cb = cb

    def show(self) -> "_FakeAlertDialogBuilder":
        self.shown.append(self)
        return self

    def dismiss(self) -> None:
        pass


def _install_sdk_stubs(temp_plugins_dir: str) -> None:
    def _jclass(name: str) -> Any:
        if name == "org.telegram.tgnet.TLRPC":
            return _FakeTLRPC
        if name == "org.telegram.messenger.MessageObject":
            return _FakeMessageObjectClass
        if name == "org.telegram.messenger.NotificationCenter":
            return _FakeNotificationCenter
        if name == "java.lang.System":
            return _FakeJSystem
        return _FakeGenericJClass(name)

    def _dynamic_proxy(_iface: Any) -> type:
        return object

    java_mod = types.ModuleType("java")
    java_mod.jclass = _jclass  # type: ignore[attr-defined]
    java_mod.dynamic_proxy = _dynamic_proxy  # type: ignore[attr-defined]
    java_lang = types.ModuleType("java.lang")
    java_lang.Boolean = _FakeJBoolean  # type: ignore[attr-defined]
    java_lang.Integer = _FakeJInteger  # type: ignore[attr-defined]
    java_util = types.ModuleType("java.util")
    java_util.ArrayList = _FakeArrayList  # type: ignore[attr-defined]

    base_plugin_mod = types.ModuleType("base_plugin")
    base_plugin_mod.BasePlugin = _StubBasePlugin  # type: ignore[attr-defined]
    base_plugin_mod.HookResult = _StubHookResult  # type: ignore[attr-defined]
    base_plugin_mod.HookStrategy = _StubHookStrategy  # type: ignore[attr-defined]
    base_plugin_mod.MethodHook = _StubMethodHook  # type: ignore[attr-defined]
    base_plugin_mod.MenuItemData = _StubMenuItemData  # type: ignore[attr-defined]
    base_plugin_mod.MenuItemType = _StubMenuItemType  # type: ignore[attr-defined]

    client_utils_mod = types.ModuleType("client_utils")

    class _FakeTranslateController:
        def setChatTranslateEnabled(self, _v: bool) -> None:
            pass

    class _FakeMessagesController:
        def getTranslateController(self) -> _FakeTranslateController:
            return _FakeTranslateController()

    client_utils_mod.get_messages_controller = lambda: _FakeMessagesController()  # type: ignore[attr-defined]
    client_utils_mod.run_on_queue = lambda fn, *_a, **_kw: threading.Thread(target=fn, daemon=True).start()  # type: ignore[attr-defined]

    android_utils_mod = types.ModuleType("android_utils")
    android_utils_mod.log = lambda _msg: None  # type: ignore[attr-defined]
    android_utils_mod.run_on_ui_thread = lambda fn, _delay=0: fn()  # type: ignore[attr-defined]

    file_utils_mod = types.ModuleType("file_utils")
    file_utils_mod.get_plugins_dir = lambda: temp_plugins_dir  # type: ignore[attr-defined]

    ui_pkg = types.ModuleType("ui")
    ui_bulletin = types.ModuleType("ui.bulletin")
    ui_bulletin.BulletinHelper = _StubBulletin  # type: ignore[attr-defined]

    ui_settings = types.ModuleType("ui.settings")
    for kind in ("Header", "Divider", "Input", "Selector", "Switch", "Text"):
        setattr(ui_settings, kind, lambda _k=kind, **kw: _StubSettingItem(_k, **kw))

    ui_alert = types.ModuleType("ui.alert")
    ui_alert.AlertDialogBuilder = _FakeAlertDialogBuilder  # type: ignore[attr-defined]

    stub_map = {
        "java": java_mod,
        "java.lang": java_lang,
        "java.util": java_util,
        "base_plugin": base_plugin_mod,
        "client_utils": client_utils_mod,
        "android_utils": android_utils_mod,
        "file_utils": file_utils_mod,
        "ui": ui_pkg,
        "ui.bulletin": ui_bulletin,
        "ui.settings": ui_settings,
        "ui.alert": ui_alert,
    }
    saved = {k: sys.modules.get(k) for k in stub_map}
    sys.modules.update(stub_map)
    return saved


def _restore_sdk_stubs(saved: Dict[str, Any]) -> None:
    for k, prev in saved.items():
        if prev is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = prev


def _load_plugin_module(temp_plugins_dir: str) -> Tuple[Any, Dict[str, Any]]:
    saved = _install_sdk_stubs(temp_plugins_dir)
    loader = importlib.machinery.SourceFileLoader("translator_plugin_under_test", PLUGIN_PATH)
    spec = importlib.util.spec_from_loader("translator_plugin_under_test", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module, saved


# ----------------------------------------------------------------------
# Real Local Mock HTTP Server (OpenAI-compatible AI + Google Translate)
# ----------------------------------------------------------------------


class _MockServerState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self.lock:
            self.ai_requests: List[Dict[str, Any]] = []
            self.ai_status_sequence: List[Tuple[int, Dict[str, Any], Dict[str, str]]] = []
            self.ai_reject_temperature_models: set = set()
            self.ai_reply_mode: str = "normal"
            self.models_list: List[str] = [
                "gpt-4o-mini", "deepseek-chat", "deepseek-chat", "claude-3-5-haiku", "o3-mini"
            ]
            self.google_t_status: int = 200
            self.google_t_hits: int = 0
            self.google_single_status: int = 200
            self.google_single_hits: int = 0
            self.google_retry_after: str = "1"


def _start_mock_server() -> Tuple[ThreadingHTTPServer, _MockServerState, str]:
    state = _MockServerState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: Any) -> None:
            pass

        def _send_json(
            self, status: int, body: Any, extra_headers: Optional[Dict[str, str]] = None
        ) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            if parsed.path.endswith("/models"):
                with state.lock:
                    models = list(state.models_list)
                self._send_json(200, {"data": [{"id": m} for m in models]})
                return
            self._send_json(404, {"error": {"message": "Not found"}})

        def do_POST(self) -> None:
            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8", errors="replace")

            # Google Translate /translate_a/t
            if parsed.path == "/translate_a/t":
                form = parse_qs(raw_body)
                q = form.get("q", [""])[0]
                with state.lock:
                    state.google_t_hits += 1
                    st = state.google_t_status
                    ra = state.google_retry_after
                if st == 429:
                    self._send_json(429, {"error": "rate limit"}, {"Retry-After": ra})
                elif st != 200:
                    self._send_json(st, {"error": "upstream error"})
                else:
                    self._send_json(200, [[f"G_T({q})", "en"]])
                return

            # Google Translate /translate_a/single
            if parsed.path == "/translate_a/single":
                form = parse_qs(raw_body)
                q = form.get("q", [""])[0]
                with state.lock:
                    state.google_single_hits += 1
                    st = state.google_single_status
                    ra = state.google_retry_after
                if st == 429:
                    self._send_json(429, {"error": "rate limit"}, {"Retry-After": ra})
                elif st != 200:
                    self._send_json(st, {"error": "upstream error"})
                else:
                    self._send_json(200, [[[f"G_SINGLE({q})", q, None, None, 10]], None, "en"])
                return

            # OpenAI-compatible /chat/completions
            if parsed.path.endswith("/chat/completions"):
                payload = json.loads(raw_body)
                with state.lock:
                    state.ai_requests.append(payload)
                    seq_item = state.ai_status_sequence.pop(0) if state.ai_status_sequence else None
                    reject_temp = payload.get("model") in state.ai_reject_temperature_models
                    reply_mode = state.ai_reply_mode

                if seq_item is not None:
                    st, body, hdrs = seq_item
                    self._send_json(st, body, hdrs)
                    return

                if reject_temp and "temperature" in payload:
                    self._send_json(
                        400,
                        {"error": {"message": "Unsupported parameter: 'temperature' is not supported with this model."}},
                    )
                    return

                user_text = payload["messages"][-1]["content"]
                if reply_mode == "think":
                    content: Any = f"<think>internal reasoning...</think>\nAI({user_text})"
                elif reply_mode == "fence":
                    content = f"```markdown\nAI({user_text})\n```"
                elif reply_mode == "list_parts":
                    content = [{"type": "text", "text": f"AI_LIST({user_text})"}]
                elif reply_mode == "unclosed_think":
                    content = "<think>running out of tokens before closing"
                elif reply_mode == "content_filter":
                    self._send_json(
                        200,
                        {"choices": [{"finish_reason": "content_filter", "message": {"content": ""}}]},
                    )
                    return
                else:
                    content = f"AI({user_text})"

                finish_reason = "length" if reply_mode == "unclosed_think" else "stop"
                self._send_json(
                    200,
                    {"choices": [{"finish_reason": finish_reason, "message": {"content": content}}]},
                )
                return

            self._send_json(404, {"error": {"message": "Unknown endpoint"}})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, state, f"http://127.0.0.1:{port}"


# ----------------------------------------------------------------------
# Helper Fake Telegram Objects
# ----------------------------------------------------------------------


class _FakeOwner:
    def __init__(self, text: str, orig_lang: str = "") -> None:
        self.message = text
        self.originalLanguage = orig_lang
        self.translatedText = None
        self.translatedVoiceTranscription = None
        self.translatedToLanguage = None
        self.summarizedOpen = False
        self.voiceTranscriptionOpen = False
        self.voiceTranscriptionFinal = False
        self.voiceTranscription = ""
        self.media = None
        self.entities = None
        self.noforwards = False


class _FakeMessage:
    def __init__(self, text: str, msg_id: int = 101, dialog_id: int = 999, orig_lang: str = "") -> None:
        self.currentAccount = 0
        self._dialog_id = dialog_id
        self._id = msg_id
        self.type = _FakeMessageObjectClass.TYPE_TEXT
        self.messageOwner = _FakeOwner(text, orig_lang=orig_lang)
        self.translated = False
        self.caption = None
        self.forceUpdate = False

    def getDialogId(self) -> int:
        return self._dialog_id

    def getId(self) -> int:
        return self._id


class _FakeController:
    def __init__(self, translating: bool = True, lang: str = "zh") -> None:
        self.translating = translating
        self.lang = lang

    def isTranslatingDialog(self, _dialog_id: int) -> bool:
        return self.translating

    def isTranslateDialogHidden(self, _dialog_id: int) -> bool:
        return False

    def getDialogTranslateTo(self, _dialog_id: int) -> str:
        return self.lang


class _FakeCallback4:
    def __init__(self) -> None:
        self.calls: List[Tuple[Any, ...]] = []
        self.done = threading.Event()

    def run(self, *args: Any) -> None:
        self.calls.append(args)
        self.done.set()


class _FakeSheet:
    def __init__(self) -> None:
        self.dismissed = False
        self.firstTranslation = True

    def isDismissed(self) -> bool:
        return self.dismissed

    def dismiss(self) -> None:
        self.dismissed = True


class _FakeSheetCallback:
    def __init__(self) -> None:
        self.success_texts: List[str] = []
        self.failed_count = 0
        self.done = threading.Event()

    def onSuccess(self, result: Any, _extra: Any = None) -> None:
        if hasattr(result, "text"):
            self.success_texts.append(result.text)
        elif hasattr(result, "result") and result.result:
            self.success_texts.append(result.result[0].text)
        self.done.set()

    def onFailed(self) -> None:
        self.failed_count += 1
        self.done.set()


# ----------------------------------------------------------------------
# Test Cases
# ----------------------------------------------------------------------


class TestTranslatorPlugin(unittest.TestCase):
    temp_dir: tempfile.TemporaryDirectory
    mod: Any
    saved_modules: Dict[str, Any]
    server: ThreadingHTTPServer
    state: _MockServerState
    base_url: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.mod, cls.saved_modules = _load_plugin_module(cls.temp_dir.name)
        cls.server, cls.state, cls.base_url = _start_mock_server()

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            cls.mod.logger.stop()
            cls.mod._http_pool.close_all()
        finally:
            _restore_sdk_stubs(cls.saved_modules)
            cls.server.shutdown()
            cls.server.server_close()
            cls.temp_dir.cleanup()

    def setUp(self) -> None:
        self.state.reset()
        _StubBulletin.reset()
        _FakeAlertDialogBuilder.shown.clear()
        self.mod.cache.clear()
        with self.mod.AiRelay._no_temp_lock:
            self.mod.AiRelay._no_temp_models.clear()
        with self.mod.AiRelay._rate_lock:
            self.mod.AiRelay._rate_limit_until.clear()
        self.plugin = self.mod.AdvancedTranslatorPlugin()
        self.plugin.on_plugin_load()
        # Route Google endpoints to our local real HTTP test server
        self.plugin._translation_runtime.provider._GOOGLE_PRIMARY_URL = f"{self.base_url}/translate_a/t"
        self.plugin._translation_runtime.provider._GOOGLE_SECONDARY_URL = f"{self.base_url}/translate_a/single"

    def tearDown(self) -> None:
        self.plugin.on_plugin_unload()

    # 1. Static AST, Metadata, Security & Compatibility Checks
    def test_ast_metadata_hygiene_and_slots(self) -> None:
        with open(PLUGIN_PATH, "r", encoding="utf-8") as f:
            source = f.read()

        # Bytecode compilation
        py_compile.compile(PLUGIN_PATH, doraise=True)

        tree = ast.parse(source, filename=PLUGIN_PATH)

        # Top-level literal metadata
        required_meta = {
            "__id__": "Translator",
            "__version__": "1.8.1",
            "__requirements__": [],
        }
        found_meta: Dict[str, Any] = {}
        base_plugin_subclasses: List[str] = []

        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name.startswith("__") and name.endswith("__"):
                    found_meta[name] = ast.literal_eval(node.value)
            elif isinstance(node, ast.ClassDef):
                for base in node.bases:
                    if isinstance(base, ast.Name) and base.id == "BasePlugin":
                        base_plugin_subclasses.append(node.name)

        for k, expected in required_meta.items():
            self.assertEqual(found_meta.get(k), expected, f"Metadata mismatch for {k}")
        for key in ("__name__", "__description__", "__author__", "__min_version__", "__category__"):
            self.assertIn(key, found_meta, f"Missing top-level literal metadata: {key}")
        self.assertEqual(base_plugin_subclasses, ["AdvancedTranslatorPlugin"])

        # No @dataclass anywhere (incompatible with plugin __name__ override)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for dec in node.decorator_list:
                    dec_name = dec.id if isinstance(dec, ast.Name) else getattr(dec, "attr", "")
                    self.assertNotEqual(dec_name, "dataclass")
            # No Python 3.11+ only AST nodes
            self.assertNotIn(type(node).__name__, ("TryStar", "TypeAlias"))

        # Zero hardcoded personal credentials / private relays
        self.assertNotIn("modelflare", source.lower())
        self.assertIsNone(re.search(r"sk-[A-Za-z0-9_-]{16,}", source))
        self.assertIsNone(re.search(r"AIza[A-Za-z0-9_-]{20,}", source))

        # Send-message translation completely removed as requested
        for removed in ("parse_send_translate_command", "auto_send_translate", "!trsend", "_create_send_subpage"):
            self.assertNotIn(removed, source)

        # Verify ChatTranslationJob __slots__ covers every assigned self.<attr>
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == "ChatTranslationJob":
                slots: set = set()
                assigned: set = set()
                for item in node.body:
                    if isinstance(item, ast.Assign):
                        for t in item.targets:
                            if isinstance(t, ast.Name) and t.id == "__slots__":
                                slots = set(ast.literal_eval(item.value))
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and sub.value.id == "self":
                        if isinstance(sub.ctx, ast.Store):
                            assigned.add(sub.attr)
                self.assertTrue(assigned.issubset(slots), f"Missing from __slots__: {assigned - slots}")

    # 2. Language Filtering & Smart CJK-English Mix
    def test_language_filtering_and_mixed_cjk(self) -> None:
        m = self.mod
        zh_only = m.excluded_languages("zh")
        self.assertEqual(zh_only, frozenset({"zh"}))
        self.assertEqual(m.excluded_languages("中文, ja / 英文"), frozenset({"zh", "ja", "en"}))

        # Pure Chinese & Chinese + tech words -> skip
        self.assertTrue(m.should_skip_source("今天天气真不错", zh_only))
        self.assertTrue(m.should_skip_source("我的 Clash 和 DeepSeek API 已经配置好了", zh_only))
        # Chinese with a casual English brand word -> skip (smart CJK mix)
        self.assertTrue(m.should_skip_source("今天下午去 Starbucks 喝杯拿铁吧", zh_only))
        # English sentence with 1-2 Chinese words -> MUST translate (not skip)
        self.assertFalse(m.should_skip_source("I really love eating 美食 in Tokyo with my friends", zh_only))
        # Pure English -> translate
        self.assertFalse(m.should_skip_source("Hello everyone, welcome to the channel!", zh_only))
        # Pure URLs / mentions / numbers -> skip even with empty exclusions
        self.assertTrue(m.should_skip_source("https://example.com @alice 12345 😅", frozenset()))
        # Native hint respected for non-CJK
        self.assertTrue(m.should_skip_source("Good morning", frozenset({"en"}), hint="en"))
        # Japanese & Korean
        self.assertTrue(m.should_skip_source("おはようございます", frozenset({"ja"})))
        self.assertFalse(m.should_skip_source("おはようございます", zh_only))
        self.assertTrue(m.should_skip_source("안녕하세요 반갑습니다", frozenset({"ko"})))

    # 3. Bilingual Display Formatting
    def test_bilingual_display_formatting(self) -> None:
        m = self.mod
        self.assertEqual(
            m.format_display_text("Hello", "你好", m.DISPLAY_MODE_ONLY_TRANSLATION),
            "你好",
        )
        self.assertEqual(
            m.format_display_text("Hello", "你好", m.DISPLAY_MODE_SOURCE_TOP),
            f"Hello{m.BILINGUAL_SEPARATOR}你好",
        )
        self.assertEqual(
            m.format_display_text("Hello", "你好", m.DISPLAY_MODE_TRANSLATION_TOP),
            f"你好{m.BILINGUAL_SEPARATOR}Hello",
        )
        # No duplication when translation equals source
        self.assertEqual(
            m.format_display_text("OK", "ok", m.DISPLAY_MODE_SOURCE_TOP),
            "ok",
        )

    # 4. AI Output Cleaning & Chunk Splitting
    def test_clean_ai_output_and_chunking(self) -> None:
        m = self.mod
        self.assertEqual(
            m.clean_ai_translation("<think>let me think\nstep 2</think>\n你好世界", "Hello world"),
            "你好世界",
        )
        self.assertEqual(
            m.clean_ai_translation("<thought>hmm</thought>Bonjour", "Hello"),
            "Bonjour",
        )
        self.assertEqual(
            m.clean_ai_translation("<think>unclosed reasoning only", "Hello"),
            "",
        )
        self.assertEqual(
            m.clean_ai_translation("```text \r\n你好\r\n```", "Hello"),
            "你好",
        )
        # Preserve fences if original had code fences
        self.assertEqual(
            m.clean_ai_translation("```py\nprint(1)\n```", "```py\nprint(1)\n```"),
            "```py\nprint(1)\n```",
        )

        # Long text chunking preserves exact separators
        para = "Sentence one here. " * 120  # ~2280 chars
        long_text = f"{para}\n\n{para}\n\n{para}"
        chunks = m.split_text_into_chunks(long_text, max_length=3500)
        self.assertGreaterEqual(len(chunks), 2)
        reconstructed = "".join(t + s for t, s in chunks)
        self.assertEqual(reconstructed, long_text)

    # 5. AiRelay Real-HTTP Tests: URLs, JSON Import, 429 Retry, 503 Retry, Reasoning Temp Retry, Think Strip, Chunking, Models
    def test_ai_relay_normalization_and_default_fallback(self) -> None:
        m = self.mod
        r1 = m.AiRelay("https://api.deepseek.com", "deepseek-chat", "Bearer test-token")
        self.assertEqual(r1.base_v1_url, "https://api.deepseek.com/v1")
        self.assertEqual(r1.endpoint, "https://api.deepseek.com/v1/chat/completions")
        self.assertEqual(r1.api_key, "test-token")

        r2 = m.AiRelay("https://example.com/custom/v1/chat/completions", "m1", "k1")
        self.assertEqual(r2.base_v1_url, "https://example.com/custom/v1")

        # Empty address defaults cleanly to neutral DEFAULT_BASE_URL
        r_default = m.AiRelay("", "m1", "k1")
        self.assertEqual(r_default.base_v1_url, m.DEFAULT_BASE_URL)

        # JSON channel import
        raw_json = json.dumps({"url": f"{self.base_url}/v1", "key": "my-secret", "model": "deepseek-chat"})
        r_json = m.AiRelay("", "", raw_json)
        self.assertEqual(r_json.base_v1_url, f"{self.base_url}/v1")
        self.assertEqual(r_json.api_key, "my-secret")
        self.assertEqual(r_json.model, "deepseek-chat")

        # Invalid URLs rejected
        with self.assertRaises(m.TranslationError):
            m.AiRelay("ftp://bad.host/v1", "m1", "k1")
        with self.assertRaises(m.TranslationError):
            m.AiRelay("https://user:pass@host/v1", "m1", "k1")

    def test_ai_relay_real_http_retries_reasoning_thinking_and_chunking(self) -> None:
        m = self.mod
        relay = m.AiRelay(
            f"{self.base_url}/v1",
            "deepseek-chat",
            "test-key",
            style_index=4,
            custom_prompt="Keep brand names untouched.",
        )

        # 429 (Retry-After: 0.5) -> 503 -> 200 success
        self.state.ai_status_sequence = [
            (429, {"error": {"message": "Rate limit"}}, {"Retry-After": "0.5"}),
            (503, {"error": {"message": "Overloaded"}}, {}),
        ]
        res = relay.translate("Hello world", "Simplified Chinese")
        self.assertEqual(res, "AI(Hello world)")
        self.assertEqual(len(self.state.ai_requests), 3)
        # Verify custom prompt injected into system prompt
        sys_prompt = self.state.ai_requests[-1]["messages"][0]["content"]
        self.assertIn("Keep brand names untouched.", sys_prompt)

        # Reasoning model rejecting temperature -> retries without temperature & caches model
        self.state.reset()
        self.state.ai_reject_temperature_models.add("o3-mini")
        r_reason = m.AiRelay(f"{self.base_url}/v1", "o3-mini", "test-key")
        self.assertEqual(r_reason.translate("Test one", "Simplified Chinese"), "AI(Test one)")
        self.assertEqual(len(self.state.ai_requests), 2)
        self.assertIn("temperature", self.state.ai_requests[0])
        self.assertNotIn("temperature", self.state.ai_requests[1])

        # Second call omits temperature immediately on attempt 1
        self.assertEqual(r_reason.translate("Test two", "Simplified Chinese"), "AI(Test two)")
        self.assertEqual(len(self.state.ai_requests), 3)
        self.assertNotIn("temperature", self.state.ai_requests[2])

        # Thinking tag stripping & list-parts content & fence stripping
        self.state.reset()
        self.state.ai_reply_mode = "think"
        self.assertEqual(relay.translate("Hi", "Simplified Chinese"), "AI(Hi)")
        self.state.ai_reply_mode = "fence"
        self.assertEqual(relay.translate("Hi", "Simplified Chinese"), "AI(Hi)")
        self.state.ai_reply_mode = "list_parts"
        self.assertEqual(relay.translate("Hi", "Simplified Chinese"), "AI_LIST(Hi)")
        self.state.ai_reply_mode = "unclosed_think"
        with self.assertRaises(m.TranslationError):
            relay.translate("Hi", "Simplified Chinese")
        self.state.ai_reply_mode = "content_filter"
        with self.assertRaises(m.TranslationError):
            relay.translate("Hi", "Simplified Chinese")

        # Long text chunking via AI (> 3500 chars)
        self.state.reset()
        p1 = "A" * 2400
        p2 = "B" * 2400
        out = relay.translate(f"{p1}\n\n{p2}", "Simplified Chinese")
        self.assertEqual(out, f"AI({p1})\n\nAI({p2})")
        self.assertEqual(len(self.state.ai_requests), 2)

        # fetch_models deduplication & case-insensitive sorting
        models = relay.fetch_models()
        self.assertEqual(models, ["claude-3-5-haiku", "deepseek-chat", "gpt-4o-mini", "o3-mini"])

        # Cancellable sleep aborts immediately
        t0 = time.monotonic()
        with self.assertRaises(m.TranslationSkipped):
            m.cancellable_sleep(5.0, cancel_check=lambda: True)
        self.assertLess(time.monotonic() - t0, 0.5)

    # 6. Google Dual-Endpoint Failover & Auto-Fallback without Cache Pollution
    def test_google_dual_endpoint_and_ai_fallback_no_cache_pollution(self) -> None:
        m = self.mod
        provider = self.plugin._translation_runtime.provider

        # Primary /translate_a/t returns 429 -> seamlessly fails over to /translate_a/single
        self.state.google_t_status = 429
        self.state.google_single_status = 200
        g_req = provider.prepare(m.GOOGLE_PROVIDER, "Simplified Chinese", "zh")
        translated, used_fb = provider.translate(g_req, "Good morning", allow_skip=False)
        self.assertEqual(translated, "G_SINGLE(Good morning)")
        self.assertFalse(used_fb)
        self.assertEqual(self.state.google_t_hits, 1)
        self.assertEqual(self.state.google_single_hits, 1)
        # Cooldown should NOT have been activated because secondary succeeded
        self.assertLessEqual(provider._google_backoff_until, time.monotonic())

        # Both Google endpoints 429 -> activates cooldown
        self.state.reset()
        self.state.google_t_status = 429
        self.state.google_single_status = 429
        with self.assertRaises(m.TranslationError):
            provider.translate(g_req, "Good evening", allow_skip=False)
        self.assertGreater(provider._google_backoff_until, time.monotonic())
        provider._google_backoff_until = 0.0

        # AI fails (HTTP 500 x3) -> auto_fallback_google=True falls back to Google
        self.state.reset()
        self.plugin.set_setting("api_provider", m.AI_PROVIDER)
        self.plugin.set_setting("ai_base_url", f"{self.base_url}/v1")
        self.plugin.set_setting("ai_api_key", "k1")
        self.plugin.set_setting("ai_model", "deepseek-chat")
        self.plugin.set_setting("auto_fallback_google", True)
        self.state.ai_status_sequence = [
            (500, {"error": "down"}, {}),
            (500, {"error": "down"}, {}),
            (500, {"error": "down"}, {}),
        ]
        ai_req = provider.prepare(m.AI_PROVIDER, "Simplified Chinese", "zh")
        out, used_fb = provider.translate(ai_req, "Fallback test", allow_skip=False)
        self.assertEqual(out, "G_T(Fallback test)")
        self.assertTrue(used_fb)

        # Verify _finish_chat does NOT cache Google fallback text under AI cache key!
        self.plugin.set_setting("enable_entire_chat_translation", True)
        self.plugin._sync_chat_hook()
        self.state.ai_status_sequence = [
            (500, {"error": "down"}, {}),
            (500, {"error": "down"}, {}),
            (500, {"error": "down"}, {}),
        ]
        msg = _FakeMessage("Need fallback", msg_id=201)
        cb = _FakeCallback4()
        job = m.ChatTranslationJob(
            _FakeController(), msg, "Need fallback", ai_req, "zh", cb, 4, False,
            self.plugin._translation_runtime.chat_revision(m.AI_PROVIDER),
            m.DISPLAY_MODE_ONLY_TRANSLATION,
        )
        self.assertTrue(self.plugin._translation_runtime.start_chat(job))
        self.assertTrue(cb.done.wait(timeout=5.0))
        self.assertEqual(cb.calls[0][2].text, "G_T(Need fallback)")
        # Crucial invariant: AI cache key MUST remain empty!
        self.assertIsNone(m.cache.get(job.cache_key, job.revision))

        # With auto_fallback_google=False, AI error propagates cleanly
        self.plugin.set_setting("auto_fallback_google", False)
        self.state.ai_status_sequence = [
            (500, {"error": "down"}, {}),
            (500, {"error": "down"}, {}),
            (500, {"error": "down"}, {}),
        ]
        with self.assertRaises(m.TranslationError):
            provider.translate(ai_req, "No fallback test", allow_skip=False)

    # 7. Whole-Chat Bilingual Zero-API Switching & Manual Single-Message Respect
    def test_bilingual_cache_reuse_and_manual_sheet_follows_engine(self) -> None:
        m = self.mod
        self.plugin.set_setting("enable_entire_chat_translation", True)
        self.plugin.set_setting("api_provider", m.AI_PROVIDER)
        self.plugin.set_setting("ai_base_url", f"{self.base_url}/v1")
        self.plugin.set_setting("ai_api_key", "k1")
        self.plugin.set_setting("ai_model", "deepseek-chat")
        self.plugin._sync_chat_hook()

        rt = self.plugin._translation_runtime
        ai_req = rt.provider.prepare(m.AI_PROVIDER, "Simplified Chinese", "zh")
        rev = rt.chat_revision(m.AI_PROVIDER)

        # First pass: display_mode = 0 -> 1 AI HTTP request, cached pure translation
        msg = _FakeMessage("Hello bilingual", msg_id=301)
        cb1 = _FakeCallback4()
        job1 = m.ChatTranslationJob(
            _FakeController(), msg, "Hello bilingual", ai_req, "zh", cb1, 4, False, rev,
            m.DISPLAY_MODE_ONLY_TRANSLATION,
        )
        self.assertTrue(rt.start_chat(job1))
        self.assertTrue(cb1.done.wait(timeout=5.0))
        self.assertEqual(cb1.calls[0][2].text, "AI(Hello bilingual)")
        self.assertEqual(len(self.state.ai_requests), 1)
        self.assertEqual(m.cache.get(job1.cache_key, rev), "AI(Hello bilingual)")

        # Switch to bilingual source-top -> 0 new AI HTTP requests!
        self.plugin._on_display_mode_change(m.DISPLAY_MODE_SOURCE_TOP)
        cb2 = _FakeCallback4()
        job2 = m.ChatTranslationJob(
            _FakeController(), msg, "Hello bilingual", ai_req, "zh", cb2, 4, False, rev,
            m.DISPLAY_MODE_SOURCE_TOP,
        )
        self.assertTrue(rt.start_chat(job2))
        self.assertTrue(cb2.done.wait(timeout=5.0))
        self.assertEqual(cb2.calls[0][2].text, f"Hello bilingual{m.BILINGUAL_SEPARATOR}AI(Hello bilingual)")
        self.assertEqual(len(self.state.ai_requests), 1)  # Zero extra HTTP calls!

        # Manual single-message sheet follows active engine (Google) and does NOT skip Chinese text
        self.plugin.set_setting("api_provider", m.GOOGLE_PROVIDER)
        self.plugin._on_display_mode_change(m.DISPLAY_MODE_ONLY_TRANSLATION)
        self.plugin._sync_chat_hook()
        sheet = _FakeSheet()
        sheet_cb = _FakeSheetCallback()
        rt.enter_sheet(sheet)
        try:
            started = rt.start_sheet("provider", "你好世界", "en", sheet_cb)
            self.assertTrue(started)
        finally:
            rt.leave_sheet()
        self.assertTrue(sheet_cb.done.wait(timeout=5.0))
        self.assertEqual(sheet_cb.success_texts, ["G_T(你好世界)"])

    # 8. Chat Quick Commands (and verify ordinary messages / removed .tr are untouched)
    def test_chat_quick_commands_only(self) -> None:
        m = self.mod

        class _Params:
            def __init__(self, msg: str) -> None:
                self.message = msg

        # Ordinary messages & removed .tr / !trsend pass straight through
        self.assertIsNone(self.plugin.on_send_message_hook(0, _Params("Hello normal chat")))
        self.assertIsNone(self.plugin.on_send_message_hook(0, _Params(".tr 你好")))
        self.assertIsNone(self.plugin.on_send_message_hook(0, _Params("!trsend")))

        # !trbi cycles 0 -> 1 -> 2 -> 0
        self.assertEqual(self.plugin._display_mode(), 0)
        res = self.plugin.on_send_message_hook(0, _Params("!trbi"))
        self.assertEqual(res.strategy, _StubHookStrategy.CANCEL)
        self.assertEqual(self.plugin._display_mode(), 1)
        self.plugin.on_send_message_hook(0, _Params("!trbi"))
        self.assertEqual(self.plugin._display_mode(), 2)
        self.plugin.on_send_message_hook(0, _Params("!trbi"))
        self.assertEqual(self.plugin._display_mode(), 0)

        # Provider switch commands
        res = self.plugin.on_send_message_hook(0, _Params("!trai"))
        self.assertEqual(res.strategy, _StubHookStrategy.CANCEL)
        self.assertEqual(self.plugin._provider_index(), m.AI_PROVIDER)

        self.plugin.on_send_message_hook(0, _Params("!trgoogle"))
        self.assertEqual(self.plugin._provider_index(), m.GOOGLE_PROVIDER)

        # !trclear clears cache
        m.cache.set("k", "v")
        self.assertEqual(m.cache.count(), 1)
        res = self.plugin.on_send_message_hook(0, _Params("!trclear"))
        self.assertEqual(res.strategy, _StubHookStrategy.CANCEL)
        self.assertEqual(m.cache.count(), 0)

    # 9. Settings UI Folding & All 3 Sub-Pages
    def test_settings_ui_and_subpages(self) -> None:
        m = self.mod

        # Google mode: clean root settings, no DeepL key, no AI test row on root
        self.plugin.set_setting("api_provider", m.GOOGLE_PROVIDER)
        root_google = self.plugin.create_settings()
        keys_google = [getattr(i, "key", None) for i in root_google]
        self.assertNotIn("deepl_api_key", keys_google)
        subpages = [i for i in root_google if getattr(i, "create_sub_fragment", None)]
        self.assertEqual(len(subpages), 3)

        # DeepL mode shows DeepL API Key input
        self.plugin.set_setting("api_provider", m.DEEPL_PROVIDER)
        root_deepl = self.plugin.create_settings()
        self.assertIn("deepl_api_key", [getattr(i, "key", None) for i in root_deepl])

        # AI mode elevates AI config + quick test button
        self.plugin.set_setting("api_provider", m.AI_PROVIDER)
        root_ai = self.plugin.create_settings()
        texts_ai = [getattr(i, "text", "") for i in root_ai]
        self.assertIn("测试 AI 翻译连接", texts_ai)

        # Invoke all 3 sub-pages cleanly
        for entry in subpages:
            sub_items = entry.create_sub_fragment()
            self.assertIsInstance(sub_items, list)
            self.assertGreater(len(sub_items), 0)

        # Blank base_url displays default api.openai.com host
        self.plugin.set_setting("ai_base_url", "")
        self.plugin.set_setting("ai_api_key", "test-key-12345")
        self.plugin.set_setting("ai_model", "gpt-4o-mini")
        self.assertIn("api.openai.com", self.plugin._ai_summary())

    # 10. JsonCache, AsyncPluginLogger Redaction & Reload Lifecycle
    def test_cache_logger_redaction_and_reload_lifecycle(self) -> None:
        m = self.mod

        # Log redaction
        raw = (
            "Authorization: Bearer sk-secret1234567890 "
            "DeepL-Auth-Key 12345678-1234-1234-1234-123456789abc:fx "
            '{"api_key":"topsecret"} '
            "https://user:pass@proxy.example.com/v1?key=abc123"
        )
        redacted = m.redact_log(raw)
        for leak in ("sk-secret1234567890", "12345678-1234", "topsecret", "user:pass", "key=abc123"):
            self.assertNotIn(leak, redacted)

        # AsyncPluginLogger survives unload -> reload cycle
        m.logger.clear()
        m.logger.info("before-reload Bearer sk-1234567890abcd")
        m.logger.flush()
        content1 = m.logger.read_all()
        self.assertIn("before-reload", content1)
        self.assertNotIn("sk-1234567890abcd", content1)

        # Unload closes HTTP pool & stops logger worker cleanly
        s_before = m.http_session()
        self.plugin.on_plugin_unload()
        self.plugin.on_plugin_load()
        s_after = m.http_session()
        self.assertIsNot(s_before, s_after)

        m.logger.info("after-reload-ok")
        m.logger.flush()
        self.assertIn("after-reload-ok", m.logger.read_all())

        # JsonCache LRU & flush persistence
        small_cache = m.JsonCache("TranslatorLruTest", max_entries=100)
        small_cache.clear()
        for i in range(120):
            small_cache.set(f"k{i}", f"v{i}", revision="r1")
        self.assertEqual(small_cache.count(), 100)
        self.assertIsNone(small_cache.get("k0", revision="r1"))
        self.assertEqual(small_cache.get("k119", revision="r1"), "v119")
        self.assertIsNone(small_cache.get("k119", revision="r2"))
        small_cache.flush()
        reloaded = m.JsonCache("TranslatorLruTest", max_entries=100)
        self.assertEqual(reloaded.get("k119", revision="r1"), "v119")
        reloaded.clear()

    # 11. Adversarial Mixed-CJK Edge Cases
    def test_mixed_cjk_adversarial_cases(self) -> None:
        m = self.mod
        zh = frozenset({"zh"})
        # 2 casual English brands in a Chinese sentence -> skip
        self.assertTrue(m.should_skip_source("我觉得这个 Starbucks 咖啡店比 Costa 更好喝", zh))
        # Chinese + English error sentence (>2 English words) -> translate!
        self.assertFalse(m.should_skip_source("我的电脑报错 Access denied when opening file", zh))
        # Chinese + Cyrillic -> translate!
        self.assertFalse(m.should_skip_source("哈哈 привет друзья", zh))
        # Short mixed greeting -> translate!
        self.assertFalse(m.should_skip_source("Hello world 你好", zh))

    # 12. Emoji Placeholder Round-Trip & DeepL Key Normalization
    def test_emoji_roundtrip_and_deepl_key_cleanup(self) -> None:
        m = self.mod
        sample = 'Hello <emoji id="42">🔥</emoji> world 👨‍👩‍👧‍👦 🚀!'
        encoded, emap = self.plugin._encode_emojis_as_html(sample)
        self.assertIn("<tg-emoji-0>", encoded)
        self.assertNotIn("🚀", encoded)
        decoded = self.plugin._decode_emojis_from_html(encoded, emap)
        self.assertEqual(decoded, sample)

        # DeepL key normalization strips accidental header prefix
        self.plugin.set_setting("deepl_api_key", "DeepL-Auth-Key abcdef12-3456:fx ")
        req = self.plugin._translation_runtime.provider.prepare(m.DEEPL_PROVIDER, "Simplified Chinese", "zh")
        self.assertEqual(req.deepl_key, "abcdef12-3456:fx")

        # Empty DeepL key raises readable error
        self.plugin.set_setting("deepl_api_key", "   ")
        with self.assertRaises(m.TranslationError):
            self.plugin._translation_runtime.provider.prepare(m.DEEPL_PROVIDER, "Simplified Chinese", "zh")

    # 13. Concurrent Chat Jobs & Stale Model Rejection
    def test_concurrent_chat_jobs_and_stale_model_rejection(self) -> None:
        m = self.mod
        self.plugin.set_setting("enable_entire_chat_translation", True)
        self.plugin.set_setting("api_provider", m.AI_PROVIDER)
        self.plugin.set_setting("ai_base_url", f"{self.base_url}/v1")
        self.plugin.set_setting("ai_api_key", "k1")
        self.plugin.set_setting("ai_model", "deepseek-chat")
        self.plugin.set_setting("chat_concurrency", 1)  # 2 concurrent workers
        self.plugin._sync_chat_hook()

        rt = self.plugin._translation_runtime
        ai_req = rt.provider.prepare(m.AI_PROVIDER, "Simplified Chinese", "zh")
        rev = rt.chat_revision(m.AI_PROVIDER)

        # Submit 6 concurrent chat jobs
        callbacks: List[_FakeCallback4] = []
        for idx in range(6):
            msg = _FakeMessage(f"Concurrent message {idx}", msg_id=500 + idx)
            cb = _FakeCallback4()
            callbacks.append(cb)
            job = m.ChatTranslationJob(
                _FakeController(), msg, f"Concurrent message {idx}", ai_req, "zh", cb, 4, False, rev,
                m.DISPLAY_MODE_ONLY_TRANSLATION,
            )
            self.assertTrue(rt.start_chat(job))

        for idx, cb in enumerate(callbacks):
            self.assertTrue(cb.done.wait(timeout=8.0), f"Job {idx} timed out")
            self.assertEqual(cb.calls[0][2].text, f"AI(Concurrent message {idx})")

        # Change model to gpt-4o-mini -> stale job built for deepseek-chat MUST be rejected
        self.plugin._save_ai_model("gpt-4o-mini")
        stale_msg = _FakeMessage("Stale job check", msg_id=601)
        stale_job = m.ChatTranslationJob(
            _FakeController(), stale_msg, "Stale job check", ai_req, "zh", _FakeCallback4(), 4, False,
            rt.chat_revision(m.AI_PROVIDER), m.DISPLAY_MODE_ONLY_TRANSLATION,
        )
        self.assertFalse(rt.start_chat(stale_job))

        # Fresh job for gpt-4o-mini succeeds
        fresh_req = rt.provider.prepare(m.AI_PROVIDER, "Simplified Chinese", "zh")
        fresh_cb = _FakeCallback4()
        fresh_job = m.ChatTranslationJob(
            _FakeController(), stale_msg, "Stale job check", fresh_req, "zh", fresh_cb, 4, False,
            rt.chat_revision(m.AI_PROVIDER), m.DISPLAY_MODE_ONLY_TRANSLATION,
        )
        self.assertTrue(rt.start_chat(fresh_job))
        self.assertTrue(fresh_cb.done.wait(timeout=5.0))
        self.assertEqual(fresh_cb.calls[0][2].text, "AI(Stale job check)")


if __name__ == "__main__":
    unittest.main(verbosity=2)
