"""端到端自动化测试套件：覆盖 WebDAV 云盘上传器 v1.8.0 的核心逻辑、真实 HTTP 协议、并发与升级兼容。"""

from __future__ import annotations

import ast
import base64
import importlib.machinery
import importlib.util
import json
import logging
import os
import posixpath
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

# 将预装的真实 requests/urllib3 路径加入 sys.path，确保测试使用真实 HTTP 协议栈
for _candidate in (
    "/opt/pipx/venvs/poetry/lib/python3.12/site-packages",
    "/opt/pipx/venvs/check-jsonschema/lib/python3.12/site-packages",
):
    if os.path.isdir(_candidate) and _candidate not in sys.path:
        sys.path.insert(0, _candidate)

import requests  # noqa: E402


PLUGIN_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "plugins",
    "webdav_123pan",
    "webdav_123pan.plugin",
)


def _install_sdk_stubs(plugins_dir: str) -> Dict[str, Any]:
    """注入精简且忠实于 exteraGram SDK 1.4.4.3 的测试桩，用于完整加载单文件 .plugin。"""
    bulletins: list = []

    class _BasePlugin:
        def __init__(self) -> None:
            self._settings: dict = {}
            self.logger = logging.getLogger("test.webdav_plugin")
            self.reload_calls = 0
            self.hooks = []
            self.menu_items = []

        def get_setting(self, key, default=None):
            return self._settings.get(key, default)

        def set_setting(self, key, value, reload_settings=False):
            self._settings[key] = value
            if reload_settings:
                self.reload_calls += 1

        def hook_method(self, method, hook, priority=0):
            self.hooks.append((method, hook, priority))
            return True

        def add_menu_item(self, data):
            self.menu_items.append(data)
            return data.item_id

    class _MethodHook:
        pass

    class _MenuItemType:
        MESSAGE_CONTEXT_MENU = "MESSAGE_CONTEXT_MENU"

    class _MenuItemData:
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

    class _AppEvent:
        START = "START"
        STOP = "STOP"
        PAUSE = "PAUSE"
        RESUME = "RESUME"

    base_plugin_mod = types.ModuleType("base_plugin")
    base_plugin_mod.BasePlugin = _BasePlugin
    base_plugin_mod.MethodHook = _MethodHook
    base_plugin_mod.MenuItemData = _MenuItemData
    base_plugin_mod.MenuItemType = _MenuItemType
    base_plugin_mod.AppEvent = _AppEvent

    hook_utils_mod = types.ModuleType("hook_utils")
    hook_utils_mod.get_private_field = lambda obj, name: getattr(obj, name, None)

    file_utils_mod = types.ModuleType("file_utils")
    file_utils_mod.get_plugins_dir = lambda: plugins_dir

    class _BulletinHelper:
        DURATION_PROLONG = 5000

        @staticmethod
        def show_info(msg, fragment=None):
            bulletins.append(("info", msg))

        @staticmethod
        def show_success(msg, fragment=None):
            bulletins.append(("success", msg))

        @staticmethod
        def show_error(msg, fragment=None):
            bulletins.append(("error", msg))

        @staticmethod
        def show_with_button(text, icon, btn, cb, fragment=None, duration=5000):
            bulletins.append(("button", text, btn, cb))

    ui_mod = types.ModuleType("ui")
    ui_bulletin_mod = types.ModuleType("ui.bulletin")
    ui_bulletin_mod.BulletinHelper = _BulletinHelper

    class _Widget:
        def __init__(self, **kwargs):
            self._kind = self.__class__.__name__
            self._kwargs = kwargs
            for k, v in kwargs.items():
                setattr(self, k, v)

    class Header(_Widget):
        pass

    class Divider(_Widget):
        pass

    class Switch(_Widget):
        pass

    class Selector(_Widget):
        pass

    class Input(_Widget):
        pass

    class Text(_Widget):
        pass

    ui_settings_mod = types.ModuleType("ui.settings")
    ui_settings_mod.Header = Header
    ui_settings_mod.Divider = Divider
    ui_settings_mod.Switch = Switch
    ui_settings_mod.Selector = Selector
    ui_settings_mod.Input = Input
    ui_settings_mod.Text = Text

    java_mod = types.ModuleType("java")
    java_mod.dynamic_proxy = lambda iface: object
    java_mod.jarray = lambda t: (lambda b: b)
    java_mod.jbyte = int

    java_lang_mod = types.ModuleType("java.lang")

    class _FakeClass:
        @staticmethod
        def forName(name):
            raise RuntimeError("No JVM in unit test")

    class _FakeInteger:
        TYPE = int

    java_lang_mod.Class = _FakeClass
    java_lang_mod.Integer = _FakeInteger
    java_lang_mod.Boolean = type("Boolean", (), {"TYPE": bool})
    java_lang_mod.Float = type("Float", (), {"TYPE": float})
    java_lang_mod.Object = object
    java_lang_mod.String = str

    org_mod = types.ModuleType("org")
    org_tg_mod = types.ModuleType("org.telegram")
    org_tg_msg_mod = types.ModuleType("org.telegram.messenger")

    class _NotificationCenter:
        fileLoaded = 1001
        fileLoadFailed = 1002

        class NotificationCenterDelegate:
            pass

        @staticmethod
        def getInstance(account):
            return types.SimpleNamespace(
                addObserver=lambda obs, eid: None,
                removeObserver=lambda obs, eid: None,
            )

    class _UserConfig:
        MAX_ACCOUNT_COUNT = 2

    class _AndroidUtilities:
        @staticmethod
        def dp(val):
            return int(val * 3)

    org_tg_msg_mod.NotificationCenter = _NotificationCenter
    org_tg_msg_mod.UserConfig = _UserConfig
    org_tg_msg_mod.AndroidUtilities = _AndroidUtilities
    org_tg_msg_mod.R = types.SimpleNamespace(raw=types.SimpleNamespace(info=1))

    modules = {
        "base_plugin": base_plugin_mod,
        "hook_utils": hook_utils_mod,
        "file_utils": file_utils_mod,
        "ui": ui_mod,
        "ui.bulletin": ui_bulletin_mod,
        "ui.settings": ui_settings_mod,
        "java": java_mod,
        "java.lang": java_lang_mod,
        "org": org_mod,
        "org.telegram": org_tg_mod,
        "org.telegram.messenger": org_tg_msg_mod,
    }
    for name, mod in modules.items():
        sys.modules[name] = mod
    return {"bulletins": bulletins}


def _load_plugin_module():
    loader = importlib.machinery.SourceFileLoader("webdav_123pan_under_test", PLUGIN_PATH)
    spec = importlib.util.spec_from_loader("webdav_123pan_under_test", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class _MockWebDavServer:
    """真实多线程本地 HTTP WebDAV 服务器，支持故障注入、重定向、429 限流、慢速卡死与校验。"""

    def __init__(self, expected_auth: Optional[tuple] = ("alice", "secret123")) -> None:
        self.expected_auth = expected_auth
        self.lock = threading.Lock()
        self.dirs: set[str] = {"/"}
        self.files: dict[str, bytes] = {}
        self.requests_log: list[tuple[str, str, dict]] = []
        self.fail_rules: dict[str, list[tuple[int, dict]]] = {}
        self.slow_put_delay: float = 0.0
        self.stall_put_event: Optional[threading.Event] = None
        self.head_missing_times: int = 0
        self.propfind_missing_times: int = 0
        self.redirect_put_to: Optional[str] = None
        self.mkcol_calls: dict[str, int] = {}

        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                pass

            def _check_auth(self) -> bool:
                if server_ref.expected_auth is None:
                    return True
                auth = self.headers.get("Authorization", "")
                user, pwd = server_ref.expected_auth
                expected = "Basic " + base64.b64encode(f"{user}:{pwd}".encode()).decode()
                if auth != expected:
                    self._send_empty(401, {"WWW-Authenticate": 'Basic realm="WebDAV"'})
                    return False
                return True

            def _send_empty(self, code: int, extra_headers: Optional[dict] = None, body: bytes = b"") -> None:
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def _pop_fail(self, method: str) -> Optional[tuple[int, dict]]:
                with server_ref.lock:
                    rules = server_ref.fail_rules.get(method)
                    if rules:
                        return rules.pop(0)
                return None

            def _norm_path(self) -> str:
                raw = unquote(self.path.split("?", 1)[0])
                if raw.startswith("/webdav"):
                    raw = raw[len("/webdav"):] or "/"
                return raw

            def do_PROPFIND(self):
                if not self._check_auth():
                    return
                norm = self._norm_path()
                with server_ref.lock:
                    server_ref.requests_log.append(("PROPFIND", norm, dict(self.headers)))
                fail = self._pop_fail("PROPFIND")
                if fail:
                    self._send_empty(fail[0], fail[1], b"injected error")
                    return
                with server_ref.lock:
                    if server_ref.propfind_missing_times > 0 and norm != "/":
                        server_ref.propfind_missing_times -= 1
                        self._send_empty(404)
                        return
                    if norm.rstrip("/") + "/" in server_ref.dirs or norm == "/":
                        xml = '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:"><d:response/></d:multistatus>'.encode()
                        self._send_empty(207, {"Content-Type": "application/xml"}, xml)
                        return
                    data = server_ref.files.get(norm)
                if data is None:
                    self._send_empty(404)
                    return
                xml = (
                    '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">'
                    f"<d:response><d:propstat><d:prop><d:getcontentlength>{len(data)}</d:getcontentlength>"
                    "</d:prop></d:propstat></d:response></d:multistatus>"
                ).encode()
                self._send_empty(207, {"Content-Type": "application/xml"}, xml)

            def do_MKCOL(self):
                if not self._check_auth():
                    return
                norm = self._norm_path().rstrip("/") + "/"
                with server_ref.lock:
                    server_ref.requests_log.append(("MKCOL", norm, dict(self.headers)))
                    server_ref.mkcol_calls[norm] = server_ref.mkcol_calls.get(norm, 0) + 1
                fail = self._pop_fail("MKCOL")
                if fail:
                    self._send_empty(fail[0], fail[1], b"mkcol fail")
                    return
                parent = posixpath.dirname(norm.rstrip("/"))
                parent = "/" if parent in {"", "/"} else parent.rstrip("/") + "/"
                with server_ref.lock:
                    if norm in server_ref.dirs:
                        self._send_empty(405)
                        return
                    if parent not in server_ref.dirs:
                        self._send_empty(409, body=b"missing parent")
                        return
                    server_ref.dirs.add(norm)
                self._send_empty(201)

            def do_HEAD(self):
                if not self._check_auth():
                    return
                norm = self._norm_path()
                with server_ref.lock:
                    server_ref.requests_log.append(("HEAD", norm, dict(self.headers)))
                    if server_ref.head_missing_times > 0:
                        server_ref.head_missing_times -= 1
                        self._send_empty(404)
                        return
                    data = server_ref.files.get(norm)
                if data is None:
                    self._send_empty(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()

            def do_PUT(self):
                norm = self._norm_path()
                with server_ref.lock:
                    server_ref.requests_log.append(("PUT", norm, dict(self.headers)))
                if not self._check_auth():
                    return
                length = int(self.headers.get("Content-Length", "0"))

                fail = self._pop_fail("PUT")
                if fail:
                    # 读完请求体再返回错误，保持 HTTP/1.1 持久连接健康
                    if length > 0:
                        self.rfile.read(length)
                    self._send_empty(fail[0], fail[1], b"put error")
                    return

                if server_ref.redirect_put_to is not None:
                    target = server_ref.redirect_put_to
                    server_ref.redirect_put_to = None
                    if length > 0:
                        self.rfile.read(length)
                    self._send_empty(307, {"Location": target})
                    return

                # 慢速/卡死模拟，用于验证即时取消
                if server_ref.stall_put_event is not None:
                    if length > 0:
                        # 只读一小块后故意挂起，模拟死连接
                        self.rfile.read(min(length, 4096))
                    server_ref.stall_put_event.wait(timeout=15.0)
                    return

                chunks = []
                remaining = length
                while remaining > 0:
                    block = self.rfile.read(min(remaining, 65536))
                    if not block:
                        break
                    chunks.append(block)
                    remaining -= len(block)
                    if server_ref.slow_put_delay > 0:
                        time.sleep(server_ref.slow_put_delay)
                payload = b"".join(chunks)

                parent = posixpath.dirname(norm)
                parent = "/" if parent in {"", "/"} else parent.rstrip("/") + "/"
                with server_ref.lock:
                    if parent not in server_ref.dirs:
                        self._send_empty(409, body=b"parent dir missing")
                        return
                    server_ref.files[norm] = payload
                self._send_empty(201)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}/webdav"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


class TestWebDavPluginV180(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="webdav_v180_test_")
        self.plugins_dir = os.path.join(self.tmpdir, "plugins")
        os.makedirs(self.plugins_dir, exist_ok=True)
        self.stubs = _install_sdk_stubs(self.plugins_dir)
        self.mod = _load_plugin_module()
        self.plugin = self.mod.Pan123WebDavPlugin()
        self.plugin.on_plugin_load()

    def tearDown(self) -> None:
        try:
            self.plugin.on_plugin_unload()
        except Exception:
            pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # ------------------------------------------------------------------
    # 1. 静态 AST 元数据、开源安全性、无硬编码私人凭据检查
    # ------------------------------------------------------------------

    def test_ast_metadata_and_no_hardcoded_secrets(self) -> None:
        with open(PLUGIN_PATH, "r", encoding="utf-8") as fh:
            source = fh.read()

        # 严禁残留任何硬编码手机号或默认密码
        self.assertIsNone(re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", source))
        self.assertIn('DEFAULT_USERNAME = ""', source)
        self.assertIn('DEFAULT_PASSWORD = ""', source)

        tree = ast.parse(source, filename=PLUGIN_PATH)
        top_literals = {}
        base_plugin_subclasses = []
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                key = node.targets[0].id
                if key.startswith("__") and key.endswith("__"):
                    top_literals[key] = ast.literal_eval(node.value)
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    if isinstance(base, ast.Name) and base.id == "BasePlugin":
                        base_plugin_subclasses.append(node.name)

        # AST 级确认没有任何类使用 @dataclass 装饰器
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for dec in node.decorator_list:
                    self.assertNotIn("dataclass", ast.dump(dec))

        self.assertEqual(top_literals["__id__"], "webdav_123pan")
        self.assertEqual(top_literals["__version__"], "1.8.0")
        self.assertEqual(top_literals["__requirements__"], [])
        self.assertEqual(len(base_plugin_subclasses), 1)
        self.assertEqual(self.mod.DEFAULT_USERNAME, "")
        self.assertEqual(self.mod.DEFAULT_PASSWORD, "")

    # ------------------------------------------------------------------
    # 2. 纯工具函数测试（文件名清洗、UTF-8 截断、URL 脱敏、大小解析、规则清洗、测速）
    # ------------------------------------------------------------------

    def test_sanitize_filename_and_utf8_truncation(self) -> None:
        # 清洗非法字符 :*?"<>|
        cleaned = self.mod.sanitize_filename('电影:《测试》*?"<>|2026?.mp4')
        for ch in ':*?"<>|/\\':
            self.assertNotIn(ch, cleaned)
        self.assertTrue(cleaned.endswith(".mp4"))

        # 超长中文文件名 UTF-8 截断且保留扩展名
        long_name = "中" * 120 + ".mkv"
        truncated = self.mod.sanitize_filename(long_name)
        self.assertLessEqual(len(truncated.encode("utf-8")), self.mod.MAX_FILENAME_UTF8_BYTES)
        self.assertTrue(truncated.endswith(".mkv"))

        # 空值 / 点号保护
        self.assertTrue(self.mod.sanitize_filename("...").startswith("telegram_"))
        self.assertTrue(self.mod.sanitize_filename("").startswith("telegram_"))

        # URL 内嵌凭据脱敏
        self.assertEqual(
            self.mod.mask_url_credentials("https://alice:TopSecret@dav.example.com:8443/webdav"),
            "https://[隐藏]@dav.example.com:8443/webdav",
        )
        self.assertEqual(
            self.mod.mask_url_credentials("https://webdav.123pan.cn/webdav"),
            "https://webdav.123pan.cn/webdav",
        )

    def test_parse_size_text_and_rules(self) -> None:
        mb, b = self.mod.parse_size_text("≤ ２.５ MB")
        self.assertAlmostEqual(mb, 2.5)
        self.assertEqual(b, int(2.5 * 1024 * 1024))

        mb, b = self.mod.parse_size_text("10兆")
        self.assertAlmostEqual(mb, 10.0)
        self.assertEqual(b, 10 * 1024 * 1024)

        self.assertEqual(self.mod.parse_size_text("abc"), (None, 0))
        self.assertEqual(self.mod.parse_size_text("nan"), (None, 0))
        self.assertEqual(self.mod.parse_size_text("inf"), (None, 0))
        self.assertEqual(self.mod.parse_size_text("-5"), (0.0, 0))

        # 规则解析必须拦截 .. 目录穿越而不抛异常
        rules = self.mod.parse_custom_folder_rules("zip=压缩包/ZIP;bad=../evil;iso=镜像:光盘")
        self.assertEqual(rules[".zip"], "压缩包/ZIP")
        self.assertNotIn(".bad", rules)
        self.assertEqual(rules[".iso"], "镜像_光盘")

    def test_speed_tracker_sliding_window(self) -> None:
        st = self.mod.SpeedTracker(window_sec=4.0)
        t0 = 100.0
        st._started_mono = t0
        st._samples.clear()
        st._samples.append((t0, 0))
        # 前 2 秒以 1 MiB/s 上传
        bps1 = st.update(2 * 1024 * 1024, now=t0 + 2.0)
        self.assertAlmostEqual(bps1, 1024 * 1024, delta=1000)
        # 随后 4 秒提速到 5 MiB/s，旧样本滑出窗口，实时速率应快速贴近新速度
        for i in range(1, 9):
            bps = st.update(2 * 1024 * 1024 + i * int(2.5 * 1024 * 1024), now=t0 + 2.0 + i * 0.5)
        self.assertGreater(bps, 3.5 * 1024 * 1024)

    def test_webdav_config_open_source_flexibility(self) -> None:
        # 默认 123 云盘且未填账密 -> 给出友好提示
        with self.assertRaises(self.mod.WebDavError) as ctx:
            self.plugin._webdav_config()
        self.assertIn("账号和密码", str(ctx.exception))

        # 自定义局域网 WebDAV 不填账密 -> 允许匿名访问（无傻逼限制！）
        self.plugin.set_setting("server", "http://192.168.1.5:5005/dav")
        self.plugin.set_setting("username", "")
        self.plugin.set_setting("password", "")
        cfg = self.plugin._webdav_config()
        self.assertEqual(cfg["server"], "http://192.168.1.5:5005/dav")
        self.assertIsNone(self.mod.WebDavClient.auth_tuple(cfg))

        # 用户清空密码后不会被强制回填
        self.plugin.set_setting("username", "tester")
        self.plugin.set_setting("password", "")
        cfg2 = self.plugin._webdav_config()
        self.assertEqual(cfg2["username"], "tester")
        self.assertEqual(cfg2["password"], "")

    # ------------------------------------------------------------------
    # 3. 异步日志器：零阻塞 + 凭据脱敏 + 滚动截断
    # ------------------------------------------------------------------

    def test_async_diagnostics_masking_and_flush(self) -> None:
        self.plugin.set_setting("username", "my_secret_user")
        self.plugin.set_setting("password", "SuperSecretPass!99")
        self.plugin._diag("连接 my_secret_user 密码 SuperSecretPass!99 测试成功")
        raw = self.plugin._diag_logger.read_all_bytes().decode("utf-8")
        self.assertNotIn("my_secret_user", raw)
        self.assertNotIn("SuperSecretPass!99", raw)
        self.assertIn("[隐藏]", raw)

    # ------------------------------------------------------------------
    # 4. SQLite v1.7.5 旧库无损迁移 + 历史统计 + Wi-Fi 队列
    # ------------------------------------------------------------------

    def test_sqlite_migration_from_v175(self) -> None:
        db_file = os.path.join(self.tmpdir, "legacy.sqlite3")
        with sqlite3.connect(db_file) as conn:
            conn.execute("CREATE TABLE backups (key TEXT PRIMARY KEY)")
            conn.execute("INSERT INTO backups VALUES ('legacy_hash_001')")
            conn.execute(
                """CREATE TABLE failed_tasks (
                    local_path TEXT PRIMARY KEY, remote_name TEXT NOT NULL,
                    signature TEXT NOT NULL, is_animation INTEGER NOT NULL DEFAULT 0,
                    download_id TEXT NOT NULL DEFAULT '', chat_title TEXT NOT NULL DEFAULT '',
                    dialog_id INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '',
                    failed_at TEXT NOT NULL DEFAULT ''
                )"""
            )
            conn.execute(
                "INSERT INTO failed_tasks VALUES ('/nonexistent/gone.mp4','gone.mp4','sig',0,'','',0,'timeout','2026-01-01')"
            )

        db = self.mod.PluginDatabase(lambda: db_file, lambda m: None)
        try:
            self.assertTrue(db.has_backup("legacy_hash_001"))
            self.assertEqual(db.backup_stats(), (1, 0))
            self.assertTrue(
                db.record_backup("new_hash_002", "demo.mp4", "/TelegramDownloads/视频/demo.mp4", 4096, "auto", "影视群")
            )
            self.assertEqual(db.backup_stats(), (2, 4096))
            recent = db.list_recent_backups(10)
            self.assertEqual(len(recent), 1)
            self.assertEqual(recent[0]["remote_name"], "demo.mp4")
            self.assertEqual(recent[0]["chat_title"], "影视群")

            # 清理失效本地文件队列
            pruned = db.prune_missing_files()
            self.assertEqual(pruned, 1)
            self.assertEqual(db.failed_count(), 0)
        finally:
            db.close()

    # ------------------------------------------------------------------
    # 5. 设置页主屏与全部子页面渲染（动态折叠 + 无异常）
    # ------------------------------------------------------------------

    def test_settings_main_and_all_subpages(self) -> None:
        # auto_upload 关闭时，自动上传子项应折叠
        self.plugin.set_setting("auto_upload", False)
        collapsed = self.plugin.create_settings()
        collapsed_keys = {getattr(w, "key", None) for w in collapsed}
        self.assertNotIn("auto_wifi_only", collapsed_keys)
        self.assertNotIn("auto_size_filter_enabled", collapsed_keys)

        # auto_upload + auto_wifi_only 开启时，子项平滑展开
        self.plugin.set_setting("auto_upload", True)
        self.plugin.set_setting("auto_wifi_only", True)
        expanded = self.plugin.create_settings()
        expanded_keys = {getattr(w, "key", None) for w in expanded}
        self.assertIn("auto_wifi_only", expanded_keys)
        self.assertIn("wifi_offline_action", expanded_keys)
        self.assertIn("auto_size_filter_enabled", expanded_keys)

        # 遍历全部子页面构造函数，确保无任何异常且返回有效控件列表
        sub_count = 0
        for widget in expanded:
            creator = getattr(widget, "create_sub_fragment", None)
            if callable(creator):
                sub_items = creator()
                self.assertIsInstance(sub_items, list)
                self.assertGreater(len(sub_items), 0)
                sub_count += 1
        self.assertEqual(sub_count, 7)

    # ------------------------------------------------------------------
    # 6. 真实 WebDAV 服务器端到端集成测试
    # ------------------------------------------------------------------

    def test_real_webdav_upload_retries_429_409_redirect_and_verify_delete(self) -> None:
        srv = _MockWebDavServer(expected_auth=("alice", "secret123"))
        # 另一个跨源目标服务器（模拟 307 重定向到无 Basic Auth 的对象存储预签名地址）
        s3_srv = _MockWebDavServer(expected_auth=None)
        try:
            self.plugin.set_setting("server", srv.base_url)
            self.plugin.set_setting("username", "alice")
            self.plugin.set_setting("password", "secret123")
            self.plugin.set_setting("remote_dir", "/TelegramDownloads/")
            self.plugin.set_setting("sort_remote_folders", True)
            self.plugin.set_setting("delete_after_upload", True)
            self.plugin.set_setting("verify_remote_size_before_delete", True)

            # 1) 连接测试（含 PROPFIND 429 自动退避重试）
            srv.fail_rules["PROPFIND"] = [(429, {"Retry-After": "1"})]
            cfg = self.plugin._webdav_config()
            status = self.plugin._webdav.test_connection(cfg)
            self.assertEqual(status, 207)

            # 2) 上传文件 + MKCOL 503 重试 + PUT 503 重试 + HEAD 首次 404 最终一致性重试 + 核验一致后删本地
            sample_path = os.path.join(self.tmpdir, "demo:movie?.mp4")
            payload = os.urandom(300 * 1024 + 17)
            with open(sample_path, "wb") as fh:
                fh.write(payload)

            srv.fail_rules["MKCOL"] = [(503, {})]
            srv.fail_rules["PUT"] = [(503, {})]
            srv.head_missing_times = 1
            srv.propfind_missing_times = 1

            ok = self.plugin._enqueue_upload(
                sample_path,
                remote_name="demo:movie?.mp4",
                source="manual",
                batch_id=None,
                allow_completed=True,
                chat_title="电影频道",
            )
            self.assertTrue(ok)
            self._wait_idle()

            expected_remote = "/TelegramDownloads/视频/demo_movie_.mp4"
            self.assertIn(expected_remote, srv.files)
            self.assertEqual(srv.files[expected_remote], payload)
            # 核验大小通过后本地文件已安全删除
            self.assertFalse(os.path.exists(sample_path))
            # 历史统计已记录
            cnt, total_b = self.plugin._db.backup_stats()
            self.assertEqual(cnt, 1)
            self.assertEqual(total_b, len(payload))

            # 3) 409 目录缓存失效自动重建（模拟用户在云端删了目录，但插件本地还缓存着）
            srv.dirs.discard("/TelegramDownloads/视频/")
            srv.dirs.discard("/TelegramDownloads/")
            sample2 = os.path.join(self.tmpdir, "clip2.mp4")
            payload2 = b"hello-409-heal" * 1024
            with open(sample2, "wb") as fh:
                fh.write(payload2)
            self.plugin.set_setting("delete_after_upload", False)
            self.plugin._enqueue_upload(sample2, "clip2.mp4", "manual", None, True)
            self._wait_idle()
            self.assertEqual(srv.files.get("/TelegramDownloads/视频/clip2.mp4"), payload2)

            # 4) 307 跨域重定向：必须从字节 0 重放且剥离 Basic Authorization 头！
            s3_srv.dirs.add("/s3bucket/")
            srv.redirect_put_to = f"http://127.0.0.1:{s3_srv.port}/webdav/s3bucket/redirected.mp4"
            sample3 = os.path.join(self.tmpdir, "redir.mp4")
            payload3 = b"redirect-body-integrity" * 5000
            with open(sample3, "wb") as fh:
                fh.write(payload3)
            self.plugin._enqueue_upload(sample3, "redir.mp4", "manual", None, True)
            self._wait_idle()
            self.assertEqual(s3_srv.files.get("/s3bucket/redirected.mp4"), payload3)
            # 确认跨域请求未携带 Authorization 密码头！
            s3_put_headers = [h for m, p, h in s3_srv.requests_log if m == "PUT"][-1]
            self.assertNotIn("Authorization", s3_put_headers)
        finally:
            srv.close()
            s3_srv.close()

    # ------------------------------------------------------------------
    # 7. 0 字节文件、超长重名改名保护、冲突策略与删前云端大小不符防误删
    # ------------------------------------------------------------------

    def test_zero_byte_conflict_modes_long_rename_and_delete_safety(self) -> None:
        srv = _MockWebDavServer(expected_auth=None)
        try:
            self.plugin.set_setting("server", srv.base_url)
            self.plugin.set_setting("remote_dir", "/TelegramDownloads/")
            self.plugin.set_setting("sort_remote_folders", True)

            # 1) 0 字节文件可正常 PUT 且不报错
            empty_file = os.path.join(self.tmpdir, "empty.mp4")
            open(empty_file, "wb").close()
            self.plugin._enqueue_upload(empty_file, "empty.mp4", "manual", None, True)
            self._wait_idle()
            self.assertEqual(srv.files.get("/TelegramDownloads/视频/empty.mp4"), b"")

            # 2) 超长 UTF-8 文件名发生冲突时，自动改名不得截断时间戳后缀！
            long_name = self.mod.sanitize_filename("影" * 90 + ".mp4")
            srv.files["/TelegramDownloads/视频/" + long_name] = b"old-bytes"
            cfg = self.plugin._config_for_upload(self.plugin._webdav_config(), long_name, empty_file)
            self.plugin.set_setting("conflict_mode", 1)
            renamed = self.plugin._resolve_remote_name(cfg, long_name)
            self.assertNotEqual(renamed, long_name)
            self.assertTrue(renamed.endswith(".mp4"))
            self.assertLessEqual(len(renamed.encode("utf-8")), self.mod.MAX_FILENAME_UTF8_BYTES)
            self.assertRegex(renamed, r"_\d{8}-\d{6}_[0-9a-f]{4}\.mp4$")

            # 3) conflict_mode=2（跳过）应抛出 RemoteFileSkipped 且不覆盖旧文件
            self.plugin.set_setting("conflict_mode", 2)
            with self.assertRaises(self.mod.RemoteFileSkipped):
                self.plugin._resolve_remote_name(cfg, long_name)

            # 4) conflict_mode=0（覆盖）保持原名
            self.plugin.set_setting("conflict_mode", 0)
            self.assertEqual(self.plugin._resolve_remote_name(cfg, long_name), long_name)

            # 5) 删本地前云端返回大小不符时，必须安全保留本地文件！
            self.plugin.set_setting("delete_after_upload", True)
            self.plugin.set_setting("verify_remote_size_before_delete", True)
            guard_file = os.path.join(self.tmpdir, "guard.mp4")
            with open(guard_file, "wb") as fh:
                fh.write(b"important-data" * 100)
            orig_size_fn = self.plugin._webdav.remote_file_size
            self.plugin._webdav.remote_file_size = lambda *a, **kw: 123  # 故意返回错误字节数
            try:
                self.plugin._enqueue_upload(guard_file, "guard.mp4", "manual", None, True)
                self._wait_idle()
                self.assertTrue(os.path.isfile(guard_file), "云端大小不符时竟然误删了本地文件！")
                self.assertIn("不符", str(self.plugin.get_setting("last_delete_status", "")))
            finally:
                self.plugin._webdav.remote_file_size = orig_size_fn
        finally:
            srv.close()

    # ------------------------------------------------------------------
    # 8. 线程池隔离验证（上传队列打满时，测试连接不饿死！）+ 真·即时取消
    # ------------------------------------------------------------------

    def test_control_pool_isolation_and_instant_cancel(self) -> None:
        srv = _MockWebDavServer(expected_auth=None)
        stall = threading.Event()
        srv.stall_put_event = stall
        try:
            self.plugin.set_setting("server", srv.base_url)
            self.plugin.set_setting("username", "")
            self.plugin.set_setting("password", "")
            self.plugin.set_setting("upload_concurrency", 0)  # 1 线程并发

            # 同时入队 4 个大任务，彻底塞满 3 个上传工作线程
            for i in range(4):
                p = os.path.join(self.tmpdir, f"big_{i}.mp4")
                with open(p, "wb") as fh:
                    fh.write(b"x" * (200 * 1024))
                self.plugin._enqueue_upload(p, f"big_{i}.mp4", "manual", None, True)

            time.sleep(0.25)

            # 此时在独立控制池发起连接测试，应在 1 秒内秒回（旧版会被死锁饿死！）
            done = threading.Event()
            t_start = time.monotonic()

            def _run_test():
                self.plugin._test_connection()
                done.set()

            self.plugin._control_executor.submit(_run_test)
            self.assertTrue(done.wait(timeout=2.0), "连接测试被上传线程池饿死了！")
            self.assertLess(time.monotonic() - t_start, 2.0)

            # 点击取消上传：必须在 2 秒内立刻中断挂起的 socket，而不是卡 300 秒，且绝不污染失败队列！
            t_cancel = time.monotonic()
            self.plugin._cancel_all_uploads(notify=False)
            self._wait_idle(timeout=3.0)
            self.assertLess(time.monotonic() - t_cancel, 2.5)
            self.assertEqual(self.plugin._db.failed_count(), 0)
        finally:
            stall.set()
            srv.close()

    # ------------------------------------------------------------------
    # 9. Wi-Fi 暂存队列、防重预检、自动补传与待确认目录 3 种动作
    # ------------------------------------------------------------------

    def test_wifi_deferred_queue_and_folder_waiting_actions(self) -> None:
        srv = _MockWebDavServer(expected_auth=None)
        try:
            self.plugin.set_setting("server", srv.base_url)
            self.plugin.set_setting("auto_upload", True)
            self.plugin.set_setting("auto_wifi_only", True)
            self.plugin.set_setting("wifi_offline_action", 0)
            self.plugin.set_setting("auto_size_filter_enabled", False)
            self.plugin.set_setting("skip_telegram_junk", True)

            # 模拟移动流量环境
            wifi_state = {"on": False}
            self.plugin._is_wifi_connected = lambda: wifi_state["on"]

            f1 = os.path.join(self.tmpdir, "12345_67890.mp4")
            with open(f1, "wb") as fh:
                fh.write(b"video-data" * 500)

            java_file = types.SimpleNamespace(getAbsolutePath=lambda: f1)
            self.plugin._on_file_loaded(0, ["12345_67890.mp4", java_file])

            # 流量下应进入 wifi_queue 而不是永久丢弃
            self.assertEqual(self.plugin._db.wifi_count(), 1)
            self.assertNotIn("/TelegramDownloads/视频/12345_67890.mp4", srv.files)

            # 连上 Wi-Fi 并回到前台，自动触发补传
            wifi_state["on"] = True
            self.plugin.on_app_event(self.mod.AppEvent.RESUME)
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if "/TelegramDownloads/视频/12345_67890.mp4" in srv.files:
                    break
                time.sleep(0.05)
            self._wait_idle()
            self.assertIn("/TelegramDownloads/视频/12345_67890.mp4", srv.files)
            self.assertEqual(self.plugin._db.wifi_count(), 0)

            # 切回移动流量再触发同一已备份文件：O(1) 防重预检直接跳过，不污染 wifi_queue
            wifi_state["on"] = False
            self.plugin._on_file_loaded(0, ["12345_67890.mp4", java_file])
            self.assertEqual(self.plugin._db.wifi_count(), 0)

            # 测试陌生扩展名待确认目录：取消任务必须释放去重锁，再选「放进文件」应上传到 /文件/
            f2 = os.path.join(self.tmpdir, "data.xyz")
            with open(f2, "wb") as fh:
                fh.write(b"custom-ext-data")
            self.plugin.set_setting("sort_unknown_by_extension", False)
            self.plugin._enqueue_upload(f2, "data.xyz", "manual", None, True)
            self.assertEqual(len(self.plugin._folder_waiting), 1)
            key = self.plugin._folder_approval_key(next(iter(self.plugin._folder_waiting.values()))[1])

            # 动作 A：取消任务 -> 彻底释放 _inflight
            self.plugin._cancel_waiting_folder(key)
            self.assertEqual(len(self.plugin._folder_waiting), 0)
            self.assertEqual(len(self.plugin._inflight), 0)

            # 动作 B：重新入队 -> 放进通用「文件」目录
            self.assertTrue(self.plugin._enqueue_upload(f2, "data.xyz", "manual", None, True))
            key2 = self.plugin._folder_approval_key(next(iter(self.plugin._folder_waiting.values()))[1])
            self.plugin._route_folder_to_general(key2)
            self._wait_idle()
            self.assertEqual(srv.files.get("/TelegramDownloads/文件/data.xyz"), b"custom-ext-data")
        finally:
            srv.close()

    # ------------------------------------------------------------------
    # 10. 自动过滤边界（大小 ≤/>、垃圾文件、黑白名单）+ 原图补下载 + TLRPC 来源识别
    # ------------------------------------------------------------------

    def test_auto_filters_photo_redownload_and_tlrpc_chat_info(self) -> None:
        # 大小严格边界测试：≤ 1 MB 跳过，> 2 MB 跳过
        self.plugin.set_setting("auto_upload", True)
        self.plugin.set_setting("auto_size_filter_enabled", True)
        self.plugin.set_setting("auto_min_size_mb", "1")
        self.plugin.set_setting("auto_max_size_mb", "2")
        self.plugin.set_setting("server", "http://127.0.0.1:9/dav")

        exact_1mb = os.path.join(self.tmpdir, "exact1mb.mp4")
        with open(exact_1mb, "wb") as fh:
            fh.write(b"a" * (1024 * 1024))
        self.plugin._on_file_loaded(0, ["exact1mb.mp4", types.SimpleNamespace(getAbsolutePath=lambda: exact_1mb)])
        self.assertIn("最小阈值", self.plugin._last_auto_size_skip)

        over_2mb = os.path.join(self.tmpdir, "over2mb.mp4")
        with open(over_2mb, "wb") as fh:
            fh.write(b"a" * (2 * 1024 * 1024 + 1))
        self.plugin._on_file_loaded(0, ["over2mb.mp4", types.SimpleNamespace(getAbsolutePath=lambda: over_2mb)])
        self.assertIn("最大上限", self.plugin._last_auto_size_skip)

        # 垃圾文件识别
        self.assertTrue(self.mod.telegram_junk_reason("/a/b/sticker.tgs", "sticker.tgs"))
        self.assertTrue(self.mod.telegram_junk_reason("/a/cache/12345_97.jpg", "12345_97.jpg"))
        self.assertTrue(self.mod.telegram_junk_reason("/a/mtproto123", "mtproto123"))
        self.assertFalse(self.mod.telegram_junk_reason("/a/video/movie.mp4", "movie.mp4"))

        # 黑白名单测试
        self.plugin.set_setting("chat_filter_mode", 1)
        self.plugin.set_setting("chat_filter_list", "@news_cn, 电影, 998877")
        self.assertTrue(self.plugin._matches_chat_filter(-100, "高清电影库", "")[0])
        self.assertTrue(self.plugin._matches_chat_filter(-200, "Other", "NEWS_CN")[0])
        self.assertTrue(self.plugin._matches_chat_filter(-998877, "无名", "")[0])
        self.assertFalse(self.plugin._matches_chat_filter(-300, "闲聊群", "random")[0])

        # TLRPC.Message peer_id 来源提取（兼容无 getDialogId 的底层对象）
        msg_mod = sys.modules["org.telegram.messenger"]
        msg_mod.MessagesController = types.SimpleNamespace(
            getInstance=lambda acc: types.SimpleNamespace(
                getChat=lambda cid: types.SimpleNamespace(title="技术/频道:测试", username="tech_ch"),
                getUser=lambda uid: types.SimpleNamespace(first_name="张", last_name="三", username="zs"),
            )
        )
        tl_msg = types.SimpleNamespace(peer_id=types.SimpleNamespace(channel_id=5566, chat_id=0, user_id=0))
        did, title, uname = self.plugin._extract_chat_info(0, tl_msg)
        self.assertEqual(did, -5566)
        self.assertEqual(title, "技术_频道_测试")
        self.assertEqual(uname, "tech_ch")

        # 原图 PhotoSize 选择与补下载调度验证
        small_ps = types.SimpleNamespace(type="i", size=100, w=40, h=40)
        large_ps = types.SimpleNamespace(type="y", size=50000, w=1280, h=720)
        photo_obj = types.SimpleNamespace(sizes=[small_ps, large_ps])
        photo_msg = types.SimpleNamespace(
            messageOwner=types.SimpleNamespace(media=types.SimpleNamespace(photo=photo_obj)),
            getId=lambda: 7788,
            getDialogId=lambda: -5566,
            getFileName=lambda: "",
            getDocument=lambda: None,
        )
        picked_photo, picked_size = self.plugin._message_photo_and_size(photo_msg)
        self.assertIs(picked_photo, photo_obj)
        self.assertIs(picked_size, large_ps)

        loaded_calls = []
        msg_mod.FileLoader = types.SimpleNamespace(
            PRIORITY_HIGH=3,
            getInstance=lambda acc: types.SimpleNamespace(
                isLoadingFile=lambda fn: False,
                loadFile=lambda *a: loaded_calls.append(a),
            ),
            getAttachFileName=lambda ps: "5566_7788.jpg",
            getMessageFileName=lambda owner: "5566_7788.jpg",
        )
        msg_mod.ImageLocation = types.SimpleNamespace(
            getForPhoto=lambda ps, ph: ("img_loc", ps, ph),
        )
        batch_id = self.plugin._start_batch()
        scheduled = self.plugin._schedule_download_upload(photo_msg, 0, batch_id, False)
        self.assertTrue(scheduled)
        self.assertEqual(len(loaded_calls), 1)
        self.assertEqual(loaded_calls[0][2], "jpg")
        self.assertIn((0, "5566_7788.jpg"), self.plugin._pending_downloads)

    # ------------------------------------------------------------------
    # 11. 并发 MKCOL 目录去重锁验证
    # ------------------------------------------------------------------

    def test_concurrent_mkcol_locked(self) -> None:
        srv = _MockWebDavServer(expected_auth=None)
        try:
            self.plugin.set_setting("server", srv.base_url)
            self.plugin.set_setting("upload_concurrency", 2)  # 3 线程并发
            for i in range(3):
                p = os.path.join(self.tmpdir, f"par_{i}.mp4")
                with open(p, "wb") as fh:
                    fh.write(b"parallel-data-" + str(i).encode())
                self.plugin._enqueue_upload(p, f"par_{i}.mp4", "manual", None, True)
            self._wait_idle()
            for i in range(3):
                self.assertIn(f"/TelegramDownloads/视频/par_{i}.mp4", srv.files)
            # 目录锁确保每个层级只 MKCOL 一次
            self.assertEqual(srv.mkcol_calls.get("/TelegramDownloads/", 0), 1)
            self.assertEqual(srv.mkcol_calls.get("/TelegramDownloads/视频/", 0), 1)
        finally:
            srv.close()

    def _wait_idle(self, timeout: float = 8.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.plugin._state_lock:
                active = len(self.plugin._tasks) - len(self.plugin._folder_waiting)
            if active <= 0:
                time.sleep(0.05)
                with self.plugin._state_lock:
                    if len(self.plugin._tasks) - len(self.plugin._folder_waiting) <= 0:
                        return
            time.sleep(0.05)
        self.fail("上传队列超时未清空")


if __name__ == "__main__":
    unittest.main(verbosity=2)
