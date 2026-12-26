"""Comprehensive 17-scenario test & 120-plugin benchmark suite for 好用的备份插件 (ayu_webdav_backup v2.0.0).

Distinction between real executed components and stubs:
- REAL executed locally: HTTP/1.1 WebDAV server (ThreadingHTTPServer with nested dirs, PROPFIND/MKCOL/HEAD/GET/PUT/DELETE,
  ETag/If-Match 412, Date header, 507/503 fault injection), ZIP packing/parsing, SHA-256 deduplication & stat cache,
  3-way settings merge, sensitive key filtering, v2 event folding & index rebuild, conflict archiving/resolution,
  snapshot isolation/locking/pruning/GC, v1 read-only migration, AST inspection, and 120-plugin performance benchmark.
- SIMULATED via Python stubs: AyuGram Android SDK (PluginsController, plugin_settings, ApplicationLoader, BuildVars,
  BasePlugin) and authenticated AES-GCM primitive (`java_gcm`) exercising real `seal`/`unseal` framing.
"""

from __future__ import annotations

import ast
import base64
import datetime
import email.utils
import hashlib
import hmac
import http.server
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import socketserver
import sys
import tempfile
import threading
import time
import tracemalloc
import types
import unittest
import urllib.parse
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_PATH = REPO_ROOT / "plugins" / "webdav_backup" / "ayu_webdav_backup.plugin"

# Thread-local active simulated Android device (allows real multi-threaded concurrent device tests!)
_TL = threading.local()
_DEFAULT_DEV: Any = None


def _current_dev():
    dev = getattr(_TL, "dev", None)
    return dev if dev is not None else _DEFAULT_DEV


def _make_plugin_source(
    pid: str,
    name: str,
    version: str = "1.0.0",
    min_version: str = "13.1.1",
    body_extra: str = "",
    author: str = "tester",
) -> bytes:
    code = (
        f'__id__ = "{pid}"\n'
        f'__name__ = "{name}"\n'
        f'__version__ = "{version}"\n'
        f'__min_version__ = "{min_version}"\n'
        f'__author__ = "{author}"\n'
        f"{body_extra}\n"
    )
    return code.encode("utf-8")


class _FakeFile:
    def __init__(self, path: Path) -> None:
        self._path = path

    def getAbsolutePath(self) -> str:
        return str(self._path)


class _FakePluginObj:
    def __init__(self, pid: str, name: str, version: str, enabled: bool, file_path: Path, author: str = "tester") -> None:
        self._id = pid
        self._name = name
        self._version = version
        self._enabled = enabled
        self._path = file_path
        self._author = author

    def getId(self) -> str:
        return self._id

    def getName(self) -> str:
        return self._name

    def getVersion(self) -> str:
        return self._version

    def getAuthor(self) -> str:
        return self._author

    def isEnabled(self) -> bool:
        return self._enabled

    def getFilePath(self) -> str:
        return str(self._path)


class _FakeValues:
    def __init__(self, items: List[Any]) -> None:
        self._items = items

    def toArray(self) -> List[Any]:
        return list(self._items)


class _FakeMap:
    def __init__(self, data: Dict[str, Any]) -> None:
        self._data = data

    def values(self) -> _FakeValues:
        return _FakeValues(list(self._data.values()))


class _FakeEngine:
    def __init__(self, ctl: "_FakeController") -> None:
        self._ctl = ctl
        self.fail_on_pids: Dict[str, str] = {}
        self.fail_once_pids: Dict[str, str] = {}
        self.corrupt_on_pids: set = set()
        self.reject_existing: bool = False

    def loadPluginFromFile(self, path: str, _a: Any, cb: Any) -> None:
        data = Path(path).read_bytes()
        tree = ast.parse(data)
        pid = pname = pver = pauthor = ""
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        if t.id == "__id__":
                            pid = ast.literal_eval(node.value)
                        elif t.id == "__name__":
                            pname = ast.literal_eval(node.value)
                        elif t.id == "__version__":
                            pver = ast.literal_eval(node.value)
                        elif t.id == "__author__":
                            pauthor = ast.literal_eval(node.value)
        if pid in self.fail_once_pids:
            msg = self.fail_once_pids.pop(pid)
            if cb is not None:
                cb.run(msg)
            return
        if pid in self.fail_on_pids:
            if cb is not None:
                cb.run(self.fail_on_pids[pid])
            return
        if self.reject_existing and pid in self._ctl.plugins:
            if cb is not None:
                cb.run("plugin already exists")
            return
        dest = self._ctl.plugins_dir / (pid + ".plugin")
        if pid in self.corrupt_on_pids:
            dest.write_bytes(data + b"\n# tampered")
        else:
            dest.write_bytes(data)
        prev_enabled = self._ctl.plugins[pid]._enabled if pid in self._ctl.plugins else False
        self._ctl.load_events.append((pid, prev_enabled))
        self._ctl.plugins[pid] = _FakePluginObj(pid, pname or pid, pver, prev_enabled, dest, author=pauthor or "tester")
        if cb is not None:
            cb.run(None)

    def getAllPluginSettings(self, _pid: str) -> Dict[str, Any]:
        return {}


class _FakeController:
    def __init__(self, pdir: Path, dev: Optional["_DeviceContext"] = None) -> None:
        self.plugins_dir = pdir
        self._dev = dev
        self.plugins: Dict[str, _FakePluginObj] = {}
        self.load_events: List[Tuple[str, bool]] = []
        self.notify_count = 0
        self.engine = _FakeEngine(self)

    def getPluginsDir(self) -> _FakeFile:
        return _FakeFile(self.plugins_dir)

    def getPlugins(self) -> _FakeMap:
        return _FakeMap(self.plugins)

    def getPluginPath(self, pid: str) -> Optional[str]:
        p = self.plugins.get(pid)
        return p.getFilePath() if p else None

    def getPluginEngine(self, _pid: str) -> _FakeEngine:
        return self.engine

    def setPluginEnabled(self, pid: str, enabled: bool, cb: Any = None) -> None:
        if pid in self.plugins:
            self.plugins[pid]._enabled = bool(enabled)
        if cb is not None:
            cb.run(None)

    def deletePlugin(self, pid: str, cb: Any = None) -> None:
        self.plugins.pop(pid, None)
        for ext in (".plugin", ".py", ".elyx", ".eaf"):
            fp = self.plugins_dir / f"{pid}{ext}"
            if fp.exists():
                fp.unlink()
        if self._dev is not None:
            # Emulate real PluginsController.deletePlugin clearing settings prefs
            self._dev.settings_store.pop(pid, None)
        if cb is not None:
            cb.run(None)

    def notifyPluginsChanged(self) -> None:
        self.notify_count += 1


class _DeviceContext:
    """Isolated simulated phone (own plugins dir, private files dir, settings store, client version)."""

    def __init__(self, root: Path, name: str, client_version: str = "13.2.0") -> None:
        self.name = name
        self.plugins_dir = root / f"plugins_{name}"
        self.private_base = root / f"files_{name}"
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        self.private_base.mkdir(parents=True, exist_ok=True)
        self.ctl = _FakeController(self.plugins_dir, dev=self)
        self.settings_store: Dict[str, Dict[str, Any]] = {}
        self.fail_settings_write_for: set = set()
        self.client_version = client_version

    def install_plugin(
        self,
        pid: str,
        name: str = "",
        version: str = "1.0.0",
        enabled: bool = True,
        settings: Optional[Dict[str, Any]] = None,
        min_version: str = "13.1.1",
        body_extra: str = "",
        author: str = "tester",
    ) -> bytes:
        src = _make_plugin_source(pid, name or pid, version, min_version, body_extra, author=author)
        fpath = self.plugins_dir / f"{pid}.plugin"
        fpath.write_bytes(src)
        self.ctl.plugins[pid] = _FakePluginObj(pid, name or pid, version, enabled, fpath, author=author)
        if settings is not None:
            self.settings_store[pid] = dict(settings)
        return src

    def remove_plugin(self, pid: str) -> None:
        self.ctl.plugins.pop(pid, None)
        for ext in (".plugin", ".py", ".elyx", ".eaf"):
            fp = self.plugins_dir / f"{pid}{ext}"
            if fp.exists():
                fp.unlink()

    @contextmanager
    def active(self):
        prev = getattr(_TL, "dev", None)
        _TL.dev = self
        try:
            yield self
        finally:
            _TL.dev = prev


def _install_sdk_stubs() -> None:
    base_plugin_mod = types.ModuleType("base_plugin")

    class BasePlugin:
        def __init__(self) -> None:
            self.id = "ayu_webdav_backup"
            self._settings: Dict[str, Any] = {}
            self.reload_calls = 0

        def get_setting(self, key: str, default: Any = None) -> Any:
            return self._settings.get(key, default)

        def set_setting(self, key: str, value: Any, reload_settings: bool = False) -> None:
            self._settings[key] = value
            if reload_settings:
                self.reload_calls += 1

        def reload_settings(self) -> None:
            self.reload_calls += 1

    base_plugin_mod.BasePlugin = BasePlugin

    android_utils_mod = types.ModuleType("android_utils")
    android_utils_mod.run_on_ui_thread = lambda fn: fn()

    class _Widget:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            if args:
                self.text = args[0]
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

    ui_mod = types.ModuleType("ui")
    ui_settings_mod = types.ModuleType("ui.settings")
    ui_settings_mod.Header = Header
    ui_settings_mod.Divider = Divider
    ui_settings_mod.Switch = Switch
    ui_settings_mod.Selector = Selector
    ui_settings_mod.Input = Input
    ui_settings_mod.Text = Text
    ui_mod.settings = ui_settings_mod

    com_mod = types.ModuleType("com")
    com_ext = types.ModuleType("com.exteragram")
    com_msg = types.ModuleType("com.exteragram.messenger")
    com_plg = types.ModuleType("com.exteragram.messenger.plugins")

    class PluginsController:
        @staticmethod
        def getInstance() -> _FakeController:
            return _current_dev().ctl

    com_plg.PluginsController = PluginsController

    org_mod = types.ModuleType("org")
    org_tg = types.ModuleType("org.telegram")
    org_msg = types.ModuleType("org.telegram.messenger")

    class ApplicationLoader:
        @staticmethod
        def getFilesDirFixed() -> _FakeFile:
            return _FakeFile(_current_dev().private_base)

    org_msg.ApplicationLoader = ApplicationLoader

    plugin_settings_mod = types.ModuleType("plugin_settings")

    def _get_all(pid: str) -> Optional[Dict[str, Any]]:
        dev = _current_dev()
        return dict(dev.settings_store[pid]) if pid in dev.settings_store else None

    def _set_all(pid: str, d: Dict[str, Any]) -> None:
        dev = _current_dev()
        if pid in dev.fail_settings_write_for:
            raise RuntimeError("simulated settings write error")
        dev.settings_store[pid] = dict(d)

    plugin_settings_mod.get_all_settings = _get_all
    plugin_settings_mod.set_all_settings = _set_all

    class _BuildVarsProxy:
        @property
        def BUILD_VERSION_STRING(self) -> str:
            dev = _current_dev()
            return dev.client_version if dev else "13.2.0"

    _bv_proxy = _BuildVarsProxy()

    java_mod = types.ModuleType("java")
    java_mod.dynamic_proxy = lambda _iface: object

    def _jclass(name: str) -> Any:
        if name == "org.telegram.messenger.BuildVars":
            return _bv_proxy
        return object

    java_mod.jclass = _jclass
    java_mod.jarray = lambda _t: (lambda x: x)
    java_mod.jbyte = int
    java_mod.jint = int
    java_mod.jboolean = bool

    client_utils_mod = types.ModuleType("client_utils")
    client_utils_mod.get_last_fragment = lambda: None

    for name, mod in {
        "base_plugin": base_plugin_mod,
        "android_utils": android_utils_mod,
        "ui": ui_mod,
        "ui.settings": ui_settings_mod,
        "com": com_mod,
        "com.exteragram": com_ext,
        "com.exteragram.messenger": com_msg,
        "com.exteragram.messenger.plugins": com_plg,
        "org": org_mod,
        "org.telegram": org_tg,
        "org.telegram.messenger": org_msg,
        "plugin_settings": plugin_settings_mod,
        "java": java_mod,
        "client_utils": client_utils_mod,
    }.items():
        sys.modules[name] = mod


def _load_plugin_module():
    loader = importlib.machinery.SourceFileLoader("ayu_webdav_backup_v2_test_mod", str(PLUGIN_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _stub_aead_gcm(key: bytes, nonce: bytes, data: bytes, aad: bytes, decrypt: bool) -> bytes:
    """Authenticated stream-cipher + HMAC-SHA256-16 stub emulating AES-256-GCM API for local non-Android tests."""
    tag_len = 16

    def _keystream(n: int) -> bytes:
        out = bytearray()
        ctr = 0
        while len(out) < n:
            out.extend(hashlib.sha256(key + nonce + ctr.to_bytes(4, "big")).digest())
            ctr += 1
        return bytes(out[:n])

    if not decrypt:
        ks = _keystream(len(data))
        ct = bytes(a ^ b for a, b in zip(data, ks))
        tag = hmac.new(key, nonce + aad + ct, hashlib.sha256).digest()[:tag_len]
        return ct + tag
    if len(data) < tag_len:
        raise ValueError("truncated ciphertext")
    ct, tag = data[:-tag_len], data[-tag_len:]
    exp = hmac.new(key, nonce + aad + ct, hashlib.sha256).digest()[:tag_len]
    if not hmac.compare_digest(tag, exp):
        raise ValueError("auth tag mismatch")
    ks = _keystream(len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks))


class _MiniWebDavServer:
    """Full-featured local HTTP/1.1 WebDAV server with nested dirs, ETag/If-Match, Date skew & fault injection."""

    def __init__(self, root: Path, username: str = "alice", password: str = "secret123") -> None:
        self.root = root
        self.dav_root = root / "dav"
        self.dav_root.mkdir(parents=True, exist_ok=True)
        self.username = username
        self.password = password
        self.lock = threading.RLock()
        self.etag_enabled = True
        self.clock_offset_sec = 0.0
        self.force_507 = False
        self.fail_put_substring: Optional[str] = None
        self.inject_412_once_on: Optional[str] = None
        self.request_log: List[Tuple[str, str, int]] = []
        self._server: Optional[socketserver.ThreadingTCPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> str:
        srv_ref = self
        expected_auth = "Basic " + base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("ascii")

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _fmt: str, *_args: Any) -> None:
                pass

            def date_time_string(self, timestamp: Optional[float] = None) -> str:
                ts = (time.time() if timestamp is None else timestamp) + srv_ref.clock_offset_sec
                return email.utils.formatdate(ts, usegmt=True)

            def _drain_body(self) -> bytes:
                cl = int(self.headers.get("Content-Length", "0") or "0")
                return self.rfile.read(cl) if cl > 0 else b""

            def _send(self, code: int, body: bytes = b"", headers: Optional[Dict[str, str]] = None) -> None:
                with srv_ref.lock:
                    srv_ref.request_log.append((self.command, self.path, code))
                self.close_connection = True
                self.send_response(code)
                self.send_header("Connection", "close")
                self.send_header("Content-Length", str(len(body)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if body and self.command != "HEAD":
                    self.wfile.write(body)

            def _check_auth(self) -> bool:
                if self.headers.get("Authorization") != expected_auth:
                    self._drain_body()
                    self._send(401, b"Unauthorized", {"WWW-Authenticate": 'Basic realm="dav"'})
                    return False
                return True

            def _fs_path(self) -> Optional[Path]:
                parsed = urllib.parse.urlsplit(self.path)
                rel = urllib.parse.unquote(parsed.path)
                if not rel.startswith("/dav"):
                    return None
                sub = rel[len("/dav"):].lstrip("/")
                target = (srv_ref.dav_root / sub).resolve()
                try:
                    target.relative_to(srv_ref.dav_root.resolve())
                except ValueError:
                    return None
                return target

            def _etag_of(self, p: Path) -> str:
                if not srv_ref.etag_enabled or not p.is_file():
                    return ""
                return '"' + hashlib.sha256(p.read_bytes()).hexdigest()[:24] + '"'

            def do_PROPFIND(self) -> None:
                if not self._check_auth():
                    return
                self._drain_body()
                with srv_ref.lock:
                    p = self._fs_path()
                    if p is None or not p.exists():
                        self._send(404, b"Not Found")
                        return
                    depth = self.headers.get("Depth", "0").strip()
                    req_path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path).rstrip("/")
                    if not req_path:
                        req_path = "/dav"
                    items: List[Tuple[str, Path]] = [(req_path + ("/" if p.is_dir() else ""), p)]
                    if depth != "0" and p.is_dir():
                        for child in sorted(p.iterdir(), key=lambda x: x.name):
                            chref = req_path + "/" + urllib.parse.quote(child.name, safe="")
                            if child.is_dir():
                                chref += "/"
                            items.append((chref, child))
                    xml_parts = ['<?xml version="1.0" encoding="utf-8"?><d:multistatus xmlns:d="DAV:">']
                    for href, fp in items:
                        st = fp.stat()
                        lm = email.utils.formatdate(st.st_mtime, usegmt=True)
                        if fp.is_dir():
                            prop = f"<d:resourcetype><d:collection/></d:resourcetype><d:getlastmodified>{lm}</d:getlastmodified>"
                        else:
                            et = self._etag_of(fp)
                            et_xml = f"<d:getetag>{xml_escape(et)}</d:getetag>" if et else ""
                            prop = (
                                f"<d:resourcetype/><d:getcontentlength>{st.st_size}</d:getcontentlength>"
                                f"<d:getlastmodified>{lm}</d:getlastmodified>{et_xml}"
                            )
                        xml_parts.append(
                            f"<d:response><d:href>{xml_escape(href)}</d:href>"
                            f"<d:propstat><d:prop>{prop}</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
                        )
                    xml_parts.append("</d:multistatus>")
                    body = "".join(xml_parts).encode("utf-8")
                self._send(207, body, {"Content-Type": "application/xml; charset=utf-8"})

            def do_MKCOL(self) -> None:
                if not self._check_auth():
                    return
                with srv_ref.lock:
                    p = self._fs_path()
                    if p is None:
                        self._send(403, b"Forbidden")
                        return
                    if p.exists():
                        self._send(405, b"Already Exists")
                        return
                    if not p.parent.exists():
                        self._send(409, b"Conflict")
                        return
                    p.mkdir()
                self._send(201, b"")

            def do_HEAD(self) -> None:
                if not self._check_auth():
                    return
                with srv_ref.lock:
                    p = self._fs_path()
                    if p is None or not p.exists():
                        self._send(404, b"")
                        return
                    hdrs: Dict[str, str] = {}
                    if p.is_file():
                        et = self._etag_of(p)
                        if et:
                            hdrs["ETag"] = et
                        hdrs["Content-Length"] = str(p.stat().st_size)
                self._send(200, b"", hdrs)

            def do_GET(self) -> None:
                if not self._check_auth():
                    return
                with srv_ref.lock:
                    p = self._fs_path()
                    if p is None or not p.is_file():
                        self._send(404, b"Not Found")
                        return
                    data = p.read_bytes()
                    et = self._etag_of(p)
                hdrs = {"Content-Type": "application/octet-stream"}
                if et:
                    hdrs["ETag"] = et
                self._send(200, data, hdrs)

            def do_PUT(self) -> None:
                if not self._check_auth():
                    return
                cl = int(self.headers.get("Content-Length", "0") or "0")
                body = self.rfile.read(cl) if cl > 0 else b""
                with srv_ref.lock:
                    if srv_ref.force_507:
                        self._send(507, b"Insufficient Storage")
                        return
                    if srv_ref.fail_put_substring and srv_ref.fail_put_substring in self.path:
                        self._send(503, b"Simulated Network Drop")
                        return
                    p = self._fs_path()
                    if p is None:
                        self._send(403, b"Forbidden")
                        return
                    if not p.parent.exists():
                        self._send(409, b"Parent Missing")
                        return
                    if srv_ref.inject_412_once_on and srv_ref.inject_412_once_on in self.path:
                        srv_ref.inject_412_once_on = None
                        self._send(412, b"Injected Concurrent ETag Conflict")
                        return
                    if srv_ref.etag_enabled:
                        if_match = self.headers.get("If-Match")
                        if if_match:
                            cur = self._etag_of(p)
                            if not cur or cur != if_match.strip():
                                self._send(412, b"Precondition Failed")
                                return
                        if_none = self.headers.get("If-None-Match")
                        if if_none and if_none.strip() == "*" and p.exists():
                            self._send(412, b"Already Exists")
                            return
                    existed = p.exists()
                    p.write_bytes(body)
                    et = self._etag_of(p)
                hdrs = {"ETag": et} if et else {}
                self._send(204 if existed else 201, b"", hdrs)

            def do_DELETE(self) -> None:
                if not self._check_auth():
                    return
                with srv_ref.lock:
                    p = self._fs_path()
                    if p is None or not p.exists():
                        self._send(404, b"")
                        return
                    if p.is_dir():
                        shutil.rmtree(p)
                    else:
                        p.unlink()
                self._send(204, b"")

        class _ThreadedTCP(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._server = _ThreadedTCP(("127.0.0.1", 0), Handler)
        port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return f"http://127.0.0.1:{port}/dav"

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


class TestAyuWebDavBackupV2(unittest.TestCase):
    """All 17 required scenarios + FlClash restore + E2EE + static compliance + 120-plugin benchmark."""

    @classmethod
    def setUpClass(cls) -> None:
        _install_sdk_stubs()
        cls.mod = _load_plugin_module()
        cls.mod.java_gcm = _stub_aead_gcm

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="ayu_v2_test_"))
        self.dav_srv = _MiniWebDavServer(self.tmp / "server")
        self.dav_url = self.dav_srv.start()
        self._created_plugins: List[Tuple[_DeviceContext, Any]] = []

    def tearDown(self) -> None:
        for dev, plg in self._created_plugins:
            try:
                with dev.active():
                    plg.on_plugin_unload()
            except Exception:
                pass
        self._created_plugins.clear()
        self.dav_srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_device(
        self,
        name: str,
        mode: int = 0,
        client_version: str = "13.2.0",
        enc_pass: str = "",
        extra_settings: Optional[Dict[str, Any]] = None,
    ):
        dev = _DeviceContext(self.tmp, name, client_version=client_version)
        with dev.active():
            plg = self.mod.CloudBackupPlugin()
            plg.on_plugin_load()
            plg.set_setting("url", self.dav_url)
            plg.set_setting("username", "alice")
            plg.set_setting("password", "secret123")
            plg.set_setting("folder", "AyuGram/Backups")
            plg.set_setting("allow_lan_http", True)
            plg.set_setting("device_name", name)
            plg.set_setting("device_mode", mode)
            plg.set_setting("auto_sync_on_resume", False)
            plg.set_setting("sync_auto_install", True)
            plg.set_setting("sync_auto_update", True)
            plg.set_setting("sync_auto_settings", True)
            plg.set_setting("sync_auto_toggles", True)
            plg.set_setting("sync_auto_deletes", False)
            plg.set_setting("sync_sensitive_settings", False)
            if enc_pass:
                plg.set_setting("backup_enc_password", enc_pass)
            for k, v in (extra_settings or {}).items():
                plg.set_setting(k, v)
            # Suppress real Android dialog/toast popups
            plg._dialog = lambda *a, **kw: None
            plg._toast = lambda *a, **kw: None
            plg._open_progress = lambda *a, **kw: types.SimpleNamespace(update=lambda *x, **y: None, close=lambda: None)
            plg._close_progress = lambda *a, **kw: None
            plg._refresh_settings_ui = lambda: None
            plg._refresh_settings_ui_async = lambda: None
        self._created_plugins.append((dev, plg))
        return dev, plg

    # ------------------------------------------------------------------
    # Static Compliance, Pure Standard WebDAV UI & Unit Tests
    # ------------------------------------------------------------------

    def test_00_static_metadata_i18n_and_no_vendor_presets(self) -> None:
        raw = PLUGIN_PATH.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), "Must be UTF-8 without BOM")
        self.assertLess(len(raw), 8 * 1024 * 1024, "Must be under 8 MB")
        self.assertEqual(self.mod.__id__, "ayu_webdav_backup")
        self.assertEqual(self.mod.__version__, "2.0.0")
        self.assertEqual(self.mod.__min_version__, "13.1.1")

        src = raw.decode("utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                self.assertNotEqual(node.id, "dataclass", "Must not use @dataclass")

        i18n = self.mod._I18N
        self.assertEqual(set(i18n.keys()), {"zh", "en", "ru"})
        self.assertEqual(set(i18n["zh"].keys()), set(i18n["en"].keys()))
        self.assertEqual(set(i18n["zh"].keys()), set(i18n["ru"].keys()))
        vendor_re = re.compile(r"123云盘|坚果云|Jianguoyun|Nutstore|Yandex|Nextcloud|Alist|123pan|Яндекс", re.I)
        cjk_re = re.compile(r"[\u4e00-\u9fff]")
        ph_re = re.compile(r"\{[a-zA-Z0-9_:.]+\}")
        for k, zh_v in i18n["zh"].items():
            zh_ph = sorted(ph_re.findall(zh_v))
            for lg in ("zh", "en", "ru"):
                val = i18n[lg][k]
                self.assertFalse(vendor_re.search(val), f"Vendor string leaked in {lg}.{k}: {val}")
                if lg != "zh":
                    self.assertFalse(cjk_re.search(val), f"CJK leaked in {lg}.{k}: {val}")
                    self.assertEqual(sorted(ph_re.findall(val)), zh_ph, f"Placeholder mismatch {lg}.{k}")

        dev, plg = self._make_device("UI-Check")
        with dev.active():
            main_widgets = plg.create_settings()
            sync_widgets = plg._create_sync_policy_subpage()
            policy_widgets = plg._create_policy_subpage()
            dev_widgets = plg._create_devices_subpage()

        # Pure standard WebDAV: no cloud_preset selector, no auto_backup switch, no Input.subtext!
        all_widgets = main_widgets + sync_widgets + policy_widgets + dev_widgets
        keys = [getattr(w, "key", "") for w in all_widgets]
        self.assertNotIn("cloud_preset", keys)
        self.assertNotIn("auto_backup", keys)
        self.assertIn("url", keys)
        self.assertIn("username", keys)
        self.assertIn("folder", keys)
        self.assertIn("device_mode", keys)
        for w in all_widgets:
            if type(w).__name__ == "Input":
                self.assertFalse(getattr(w, "subtext", ""), f"Input {getattr(w, 'key', '')} must not set subtext")
            if getattr(w, "key", "") == "auto_sync_on_resume":
                self.assertFalse(getattr(w, "default", True), "auto_sync_on_resume must default to False")

        # Clean unload tears down worker state
        with dev.active():
            plg.on_plugin_load()
            self.assertTrue(plg._alive())
            plg.on_plugin_unload()
            self.assertFalse(plg._alive())

    def test_00b_crypto_merge_sensitive_and_url_security(self) -> None:
        # 3-way merge
        base = {"a": 1, "b": 2, "c": 3}
        loc = {"a": 10, "b": 2, "c": 3}
        rem = {"a": 1, "b": 20, "c": 3, "d": 4}
        merged, conflicts = self.mod.three_way_merge_settings(base, loc, rem)
        self.assertEqual(conflicts, [])
        self.assertEqual(merged, {"a": 10, "b": 20, "c": 3, "d": 4})

        # Sensitive filter & preservation
        self.assertTrue(self.mod.is_sensitive_key("openai_api_key"))
        self.assertTrue(self.mod.is_sensitive_key("webdav_password"))
        self.assertFalse(self.mod.is_sensitive_key("font_size"))
        pres = self.mod.merge_preserving_sensitive(
            {"api_key": "local-secret", "theme": "dark"},
            {"api_key": "remote-secret", "theme": "light", "lang": "en"},
            include_sensitive=False,
        )
        self.assertEqual(pres, {"api_key": "local-secret", "theme": "light", "lang": "en"})

        # E2EE seal/unseal
        pt = b"hello v2 encrypted payload" * 50
        ct = self.mod.seal(pt, "StrongPassphrase!123")
        self.assertTrue(ct.startswith(self.mod.MAGIC))
        self.assertEqual(self.mod.unseal(ct, "StrongPassphrase!123"), pt)
        with self.assertRaises(self.mod.BackupError):
            self.mod.unseal(ct, "WrongPassphrase!123")
        tampered = bytearray(ct)
        tampered[-1] ^= 0xFF
        with self.assertRaises(self.mod.BackupError):
            self.mod.unseal(bytes(tampered), "StrongPassphrase!123")

        # Public HTTP blocked, LAN HTTP gated
        with self.assertRaises(self.mod.BackupError):
            self.mod.validate_dav_url("http://example.com/dav", allow_lan_http=True)
        with self.assertRaises(self.mod.BackupError):
            self.mod.validate_dav_url("http://192.168.1.10/dav", allow_lan_http=False)
        self.assertEqual(self.mod.validate_dav_url("http://192.168.1.10/dav", allow_lan_http=True).scheme, "http")

        # Log sanitization
        redacted = self.mod.sanitize_log_text("Authorization: Basic abc123 password=mysecret token=xyz")
        self.assertNotIn("abc123", redacted)
        self.assertNotIn("mysecret", redacted)
        self.assertNotIn("xyz", redacted)

    # ------------------------------------------------------------------
    # Scenario 1: Main Device (12 plugins) vs Old Device (1 outdated plugin)
    # ------------------------------------------------------------------

    def test_01_main_12_plugins_vs_old_device_1_outdated_plugin(self) -> None:
        main_dev, main_plg = self._make_device("Xiaomi-17-Pro", mode=0)
        for i in range(1, 13):
            main_dev.install_plugin(f"plg_{i:02d}", f"Plugin {i}", version="2.0.0", enabled=(i % 2 == 1), settings={"k": i})
        with main_dev.active():
            main_plg._backup()
            main_plg._sync_incremental(manual=True)

        old_dev, old_plg = self._make_device("Old-Phone", mode=0, extra_settings={"sync_auto_install": False})
        old_dev.install_plugin("plg_01", "Plugin 1", version="1.0.0", enabled=False, settings={"k": 999}, body_extra="# old")
        with old_dev.active():
            old_plg._backup()
            old_plg._sync_incremental(manual=True)
            conflicts = old_plg._get_conflicts()
            self.assertIn("plg_01:code", conflicts)
            self.assertEqual(conflicts["plg_01:code"]["kind"], "first_connect")

        # Verify Main's cloud code v2.0.0 was NEVER overwritten by Old's v1.0.0!
        with main_dev.active():
            store = main_plg._store(main_plg._dav())
            idx, _, _ = store.load_index()
            self.assertEqual(idx["plugins"]["plg_01"]["code"]["version"], "2.0.0")
            self.assertEqual(len(idx["plugins"]), 12)
            snaps = store.list_all_snapshots()
            self.assertEqual(len(snaps), 2)
            self.assertEqual({s["device_id"] for s in snaps}, {main_plg._device_id(), old_plg._device_id()})

        # Now switch Old-Phone to receive_only (mode=1) -> safely upgrades to v2.0.0 without touching cloud!
        old_plg.set_setting("device_mode", 1)
        old_plg.set_setting("sync_auto_install", True)
        with old_dev.active():
            old_plg._sync_incremental(manual=True)
            self.assertEqual(old_dev.ctl.plugins["plg_01"].getVersion(), "2.0.0")
            self.assertEqual(len(old_dev.ctl.plugins), 12)

    # ------------------------------------------------------------------
    # Scenario 2: Brand-New Device (0 plugins) First Connect
    # ------------------------------------------------------------------

    def test_02_new_empty_device_first_connect(self) -> None:
        dev_a, plg_a = self._make_device("Main-A", mode=0)
        dev_a.install_plugin("alpha", "Alpha", version="1.2.0", enabled=True, settings={"theme": "blue"})
        dev_a.install_plugin("beta", "Beta", version="3.0.0", enabled=False, settings={"limit": 50})
        with dev_a.active():
            plg_a._sync_incremental(manual=True)

        dev_b, plg_b = self._make_device("BrandNew-B", mode=0, extra_settings={"sync_auto_install": True})
        with dev_b.active():
            plg_b._sync_incremental(manual=True)
            self.assertEqual(set(dev_b.ctl.plugins.keys()), {"alpha", "beta"})
            self.assertTrue(dev_b.ctl.plugins["alpha"].isEnabled())
            self.assertFalse(dev_b.ctl.plugins["beta"].isEnabled())
            self.assertEqual(dev_b.settings_store["alpha"], {"theme": "blue"})
            # Empty phone should not have created any empty rollback ZIP
            rbs = self.mod.list_rollback_files(self.mod.private_root())
            self.assertEqual(len(rbs), 0)

    # ------------------------------------------------------------------
    # Scenario 3: Old Device Offline 30 Days + Clock Skew
    # ------------------------------------------------------------------

    def test_03_offline_30_days_and_clock_skew(self) -> None:
        dev_a, plg_a = self._make_device("Phone-A", mode=0)
        dev_b, plg_b = self._make_device("Phone-B", mode=0)
        dev_a.install_plugin("trans", "Translator", version="1.0.0", settings={"lang": "zh"})
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)

        # Device A updates twice while Device B is offline for 30 days
        dev_a.install_plugin("trans", "Translator", version="1.1.0", body_extra="# v11")
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        dev_a.install_plugin("trans", "Translator", version="1.2.0", body_extra="# v12")
        with dev_a.active():
            plg_a._sync_incremental(manual=True)

        # Simulate Device B has huge clock skew (+600s) and comes back online untouched -> cleanly updates to 1.2.0 + warns clock skew
        self.dav_srv.clock_offset_sec = 600.0
        with dev_b.active():
            res = plg_b._sync_incremental(manual=True)
            self.assertIsNotNone(res)
            self.assertEqual(dev_b.ctl.plugins["trans"].getVersion(), "1.2.0")
            self.assertRegex(res[1], r"(59\d|60\d)")

    # ------------------------------------------------------------------
    # Scenario 4: Two Devices Simultaneously Backup + Concurrent ETag 412 Retry
    # ------------------------------------------------------------------

    def test_04_concurrent_backups_and_etag_412_retry(self) -> None:
        dev_a, plg_a = self._make_device("Concurrent-A", mode=0)
        dev_b, plg_b = self._make_device("Concurrent-B", mode=0)
        dev_a.install_plugin("pa", "PA", version="1.0.0")
        dev_b.install_plugin("pb", "PB", version="1.0.0")

        errs: List[Exception] = []

        def run_a():
            try:
                with dev_a.active():
                    plg_a._backup()
                    plg_a._sync_incremental(manual=True)
            except Exception as e:
                errs.append(e)

        def run_b():
            try:
                with dev_b.active():
                    plg_b._backup()
                    plg_b._sync_incremental(manual=True)
            except Exception as e:
                errs.append(e)

        t1 = threading.Thread(target=run_a)
        t2 = threading.Thread(target=run_b)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)
        self.assertEqual(errs, [])

        # Explicitly inject HTTP 412 on next sync-index PUT to verify optimistic concurrency re-fetch & retry!
        dev_a.install_plugin("pc", "PC", version="1.0.0")
        self.dav_srv.inject_412_once_on = "v2/manifests/sync-index.json"
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
            store = plg_a._store(plg_a._dav())
            idx, _, _ = store.load_index()
            self.assertTrue({"pa", "pb", "pc"}.issubset(set(idx["plugins"].keys())))
            snaps = store.list_all_snapshots()
            self.assertEqual(len(snaps), 2)
        self.assertTrue(any(code == 412 for _, p, code in self.dav_srv.request_log if "sync-index.json" in p))

    # ------------------------------------------------------------------
    # Scenario 5: Simultaneous Same-Plugin Code & Same-Key Settings Conflict + Resolution
    # ------------------------------------------------------------------

    def test_05_simultaneous_same_plugin_code_and_settings_conflict(self) -> None:
        dev_a, plg_a = self._make_device("Phone-A", mode=0)
        dev_b, plg_b = self._make_device("Phone-B", mode=0)
        dev_a.install_plugin("shared", "Shared", version="1.0.0", settings={"color": "red", "only_a": 1})
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)

        # Both edit code AND same settings key "color" independently (preserving base only_a on B)
        dev_a.install_plugin("shared", "Shared", version="1.1.0-A", settings={"color": "blue", "only_a": 2}, body_extra="# A")
        dev_b.install_plugin("shared", "Shared", version="1.1.0-B", settings={"color": "green", "only_a": 1, "only_b": 3}, body_extra="# B")

        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)
            confs = plg_b._get_conflicts()
            self.assertIn("shared:code", confs)
            self.assertIn("shared:settings", confs)
            self.assertEqual(confs["shared:settings"]["conflict_keys"], ["color"])
            # Local code was NOT silently overwritten!
            self.assertEqual(dev_b.ctl.plugins["shared"].getVersion(), "1.1.0-B")

            # Repeating sync while conflict is unresolved must NOT create duplicate conflict archives!
            conf_dir = self.dav_srv.dav_root / "AyuGram/Backups/v2/conflicts"
            before_files = sorted(p.name for p in conf_dir.glob("*.json"))
            plg_b._sync_incremental(manual=True)
            after_files = sorted(p.name for p in conf_dir.glob("*.json"))
            self.assertEqual(before_files, after_files)

            # Resolve code with use_cloud (adopt A's 1.1.0-A) and settings with merge_local (keep B's "color":"green" + A's "only_a":2 + B's "only_b":3)
            plg_b.resolve_conflict("shared:code", "use_cloud")
            plg_b.resolve_conflict("shared:settings", "merge_local")
            self.assertEqual(dev_b.ctl.plugins["shared"].getVersion(), "1.1.0-A")
            self.assertEqual(dev_b.settings_store["shared"], {"color": "green", "only_a": 2, "only_b": 3})
            self.assertEqual(plg_b._get_conflicts(), {})
            self.assertEqual(list(conf_dir.glob("*.json")), [])

    # ------------------------------------------------------------------
    # Scenario 6: Different Settings Keys Auto-Merge + Sensitive Keys Isolated
    # ------------------------------------------------------------------

    def test_06_different_settings_keys_automerge_and_sensitive_isolation(self) -> None:
        dev_a, plg_a = self._make_device("Phone-A", mode=0)
        dev_b, plg_b = self._make_device("Phone-B", mode=0)
        dev_a.install_plugin("ai_chat", "AI Chat", version="1.0.0", settings={"model": "v1", "temp": 0.5, "api_key": "KEY-A"})
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)
            # B sets its own sensitive api_key locally
            dev_b.settings_store["ai_chat"]["api_key"] = "KEY-B"

        # A changes "model", B changes "temp" concurrently
        dev_a.settings_store["ai_chat"]["model"] = "v2"
        dev_b.settings_store["ai_chat"]["temp"] = 0.9

        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)
            self.assertEqual(plg_b._get_conflicts(), {})
            # B got A's model=v2, kept its own temp=0.9 AND preserved its own sensitive KEY-B!
            self.assertEqual(dev_b.settings_store["ai_chat"], {"model": "v2", "temp": 0.9, "api_key": "KEY-B"})
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
            # A got B's temp=0.9 AND preserved its own sensitive KEY-A!
            self.assertEqual(dev_a.settings_store["ai_chat"], {"model": "v2", "temp": 0.9, "api_key": "KEY-A"})

    # ------------------------------------------------------------------
    # Scenario 7: Upgrade, Intentional Downgrade, Delete (Default vs Opt-in) & Reinstall
    # ------------------------------------------------------------------

    def test_07_upgrade_downgrade_delete_and_reinstall(self) -> None:
        dev_a, plg_a = self._make_device("Phone-A", mode=0)
        dev_b, plg_b = self._make_device("Phone-B", mode=0)
        dev_a.install_plugin("tool", "Tool", version="2.0.0", enabled=True, body_extra="# v20")
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)
            self.assertEqual(dev_b.ctl.plugins["tool"].getVersion(), "2.0.0")

        # Intentional downgrade on A from 2.0.0 -> 1.9.0 (lineage matches remote_rev -> cleanly propagates!)
        dev_a.install_plugin("tool", "Tool", version="1.9.0", enabled=True, body_extra="# v19")
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)
            self.assertEqual(dev_b.ctl.plugins["tool"].getVersion(), "1.9.0")

        # Default local deletion on A stays LOCAL ONLY (does NOT disable B!)
        dev_a.remove_plugin("tool")
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)
            self.assertTrue(dev_b.ctl.plugins["tool"].isEnabled())

        # Now enable sync_auto_deletes on both -> A removes again -> B gets disabled safely
        dev_a.install_plugin("tool", "Tool", version="1.9.0", enabled=True, body_extra="# v19")
        plg_a.set_setting("sync_auto_deletes", True)
        plg_b.set_setting("sync_auto_deletes", True)
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        dev_a.remove_plugin("tool")
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)
            self.assertFalse(dev_b.ctl.plugins["tool"].isEnabled())

        # Reinstall on A -> clears deleted tombstone
        dev_a.install_plugin("tool", "Tool", version="2.1.0", enabled=True, body_extra="# v21")
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
            store = plg_a._store(plg_a._dav())
            idx, _, _ = store.load_index()
            self.assertFalse(idx["plugins"]["tool"]["deleted"]["value"])
            self.assertEqual(idx["plugins"]["tool"]["code"]["version"], "2.1.0")

    # ------------------------------------------------------------------
    # Scenario 8: Snapshot Retention Pruning, Locking & GC Reference Protection
    # ------------------------------------------------------------------

    def test_08_snapshot_pruning_locking_and_gc_protection(self) -> None:
        # Retention option index 0 = keep 5 unlocked snapshots per device
        dev_a, plg_a = self._make_device("Phone-A", mode=0, extra_settings={"cloud_retention": 0})
        dev_b, plg_b = self._make_device("Phone-B", mode=0, extra_settings={"cloud_retention": 0})
        dev_a.install_plugin("p1", "P1", version="1.0.0")
        dev_b.install_plugin("p2", "P2", version="1.0.0")

        with dev_b.active():
            plg_b._backup()
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
            plg_a._backup()
            store = plg_a._store(plg_a._dav())
            first_a = [s for s in store.list_all_snapshots() if s["device_id"] == plg_a._device_id()][0]
            # Lock the first snapshot!
            plg_a._toggle_snapshot_lock(first_a)
            for _ in range(6):
                time.sleep(0.02)
                plg_a._backup()
            snaps = store.list_all_snapshots()
            a_snaps = [s for s in snaps if s["device_id"] == plg_a._device_id()]
            b_snaps = [s for s in snaps if s["device_id"] == plg_b._device_id()]
            # Locked first snapshot + 5 newest unlocked = 6 for A (1 unlocked pruned); B's snapshot untouched!
            self.assertEqual(len(b_snaps), 1)
            self.assertEqual(len(a_snaps), 6)
            self.assertIn(first_a["name"], [s["name"] for s in a_snaps])

            # GC reference protection + 24h grace period test:
            code_dir = self.dav_srv.dav_root / "AyuGram/Backups/v2/objects/code"
            recent_orphan = code_dir / ("a" * 64 + ".bin")
            old_orphan = code_dir / ("b" * 64 + ".bin")
            recent_orphan.write_bytes(b"recent-orphan")
            old_orphan.write_bytes(b"old-orphan")
            old_ts = time.time() - (26 * 3600)
            os.utime(old_orphan, (old_ts, old_ts))

            stats = store.compute_storage_and_gc(run_gc=True)
            self.assertEqual(stats["gc_removed"], 1)
            self.assertFalse(old_orphan.exists(), "Orphan older than 24h should be removed")
            self.assertTrue(recent_orphan.exists(), "Orphan within 24h grace period must be preserved")
            live_sha = store.load_index()[0]["plugins"]["p1"]["code"]["sha256"]
            self.assertTrue((code_dir / (live_sha + ".bin")).exists(), "Referenced live object must never be deleted")

    # ------------------------------------------------------------------
    # Scenario 9: Mid-Upload Network Interruption (Data-Before-Index Safety)
    # ------------------------------------------------------------------

    def test_09_mid_upload_network_drop(self) -> None:
        dev_a, plg_a = self._make_device("Phone-A", mode=0)
        dev_a.install_plugin("net_test", "NetTest", version="1.0.0")
        self.dav_srv.fail_put_substring = "v2/events/"
        with dev_a.active():
            with self.assertRaises(self.mod.BackupError):
                plg_a._sync_incremental(manual=True)
            # Base state was NOT prematurely saved and index has NO dangling pointer!
            self.assertEqual(plg_a._get_base_state(), {})
            self.dav_srv.fail_put_substring = None
            store = plg_a._store(plg_a._dav())
            idx, _, _ = store.load_index()
            self.assertEqual(idx["plugins"], {})
            # Retry now succeeds cleanly!
            plg_a._sync_incremental(manual=True)
            idx2, _, _ = store.load_index()
            self.assertIn("net_test", idx2["plugins"])

    # ------------------------------------------------------------------
    # Scenario 10: Corrupted Cloud sync-index.json Auto-Rebuild from v2/events/
    # ------------------------------------------------------------------

    def test_10_corrupted_index_auto_rebuild(self) -> None:
        dev_a, plg_a = self._make_device("Phone-A", mode=0)
        dev_a.install_plugin("alpha", "Alpha", version="1.0.0", settings={"x": 1})
        dev_a.install_plugin("beta", "Beta", version="2.0.0", settings={"y": 2})
        with dev_a.active():
            plg_a._sync_incremental(manual=True)

        # Corrupt v2/manifests/sync-index.json on the server!
        idx_file = self.dav_srv.dav_root / "AyuGram/Backups/v2/manifests/sync-index.json"
        idx_file.write_bytes(b"{CORRUPTED_JSON_DATA!!!")

        dev_b, plg_b = self._make_device("Phone-B", mode=0)
        with dev_b.active():
            res = plg_b._sync_incremental(manual=True)
            self.assertIsNotNone(res)
            self.assertEqual(set(dev_b.ctl.plugins.keys()), {"alpha", "beta"})
            self.assertEqual(dev_b.ctl.plugins["beta"].getVersion(), "2.0.0")
            self.assertIn(self.mod._t("sync_rebuilt_note"), res[1])

    # ------------------------------------------------------------------
    # Scenario 11: Corrupted ZIP, Path Traversal & Zip-Bomb Rejection
    # ------------------------------------------------------------------

    def test_11_corrupted_zip_traversal_and_zip_bomb(self) -> None:
        # 1. Corrupt bytes
        with self.assertRaises(self.mod.BackupError):
            self.mod.parse_zip(b"not-a-zip-archive")

        # 2. Path traversal entry
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../evil.py", b"print(1)")
            zf.writestr("manifest.json", b'{"schema":2,"plugins":{}}')
        with self.assertRaises(self.mod.BackupError):
            self.mod.parse_zip(buf.getvalue())

        # 3. Abnormal compression ratio zip-bomb (> 100x ratio)
        buf2 = io.BytesIO()
        with zipfile.ZipFile(buf2, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            big_zero = b"0" * (2 * 1024 * 1024)  # 2 MiB of zeros compresses to ~2 KiB (> 500x ratio!)
            zf.writestr("manifest.json", json.dumps({"schema": 2, "plugins": {"bomb": {"file": "plugins/bomb.plugin", "sha256": hashlib.sha256(big_zero).hexdigest()}}}))
            zf.writestr("plugins/bomb.plugin", big_zero)
        with self.assertRaises(self.mod.BackupError):
            self.mod.parse_zip(buf2.getvalue())

    # ------------------------------------------------------------------
    # Scenario 12: WebDAV Space Full (HTTP 507)
    # ------------------------------------------------------------------

    def test_12_webdav_space_full_507(self) -> None:
        dev_a, plg_a = self._make_device("Phone-A", mode=0)
        dev_a.install_plugin("p1", "P1", version="1.0.0")
        with dev_a.active():
            plg_a._sync_incremental(manual=True)

        self.dav_srv.force_507 = True
        dev_a.install_plugin("p2", "P2", version="1.0.0")
        with dev_a.active():
            with self.assertRaises(self.mod.BackupError) as ctx:
                plg_a._backup()
            self.assertIn("507", str(ctx.exception))
            self.dav_srv.force_507 = False
            # Existing index remained completely intact
            store = plg_a._store(plg_a._dav())
            self.assertIn("p1", store.load_index()[0]["plugins"])

    # ------------------------------------------------------------------
    # Scenario 13: WebDAV Without ETag / If-Match Support (Safe Fallback)
    # ------------------------------------------------------------------

    def test_13_webdav_without_etag_safe_fallback(self) -> None:
        self.dav_srv.etag_enabled = False
        dev_a, plg_a = self._make_device("NoETag-A", mode=0)
        dev_b, plg_b = self._make_device("NoETag-B", mode=0)
        dev_a.install_plugin("from_a", "FromA", version="1.0.0")
        dev_b.install_plugin("from_b", "FromB", version="1.0.0")

        with dev_a.active():
            dav = plg_a._dav()
            dav.ensure_folder()
            self.assertFalse(dav.check_access_and_capabilities())
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)
            # Even if sync-index.json were clobbered on a non-ETag server, rebuilding from per-device v2/events/ recovers BOTH!
            store = plg_b._store(plg_b._dav())
            rebuilt = store.rebuild_index_from_events()
            self.assertEqual(set(rebuilt["plugins"].keys()), {"from_a", "from_b"})

    # ------------------------------------------------------------------
    # Scenario 14: Mixed v1.1.0 & v2.0.0 Coexistence + Read-Only v1 Migration
    # ------------------------------------------------------------------

    def test_14_v1_v2_coexistence_and_readonly_migration(self) -> None:
        # Seed legacy v1.1.0 root files inside AyuGram/Backups/
        root_bkp = self.dav_srv.dav_root / "AyuGram/Backups"
        root_bkp.mkdir(parents=True, exist_ok=True)
        leg_src = _make_plugin_source("legacy_plg", "Legacy Plugin", version="1.0.0")
        leg_zip, _ = self.mod.build_zip(
            {"legacy_plg": ({"name": "Legacy Plugin", "version": "1.0.0", "enabled": True, "settings": {"v": 7}, "extension": ".plugin"}, leg_src)},
            [],
        )
        leg_zip_name = "ayu-20260101T120000Z-abcdef123456.zip"
        (root_bkp / leg_zip_name).write_bytes(leg_zip)
        leg_sync = {
            "schema": 1,
            "plugins": {"legacy_plg": {"name": "Legacy Plugin", "enabled": True, "rev": 3, "updated_at": 1700000000.0}},
        }
        (root_bkp / "sync-state.json").write_bytes(json.dumps(leg_sync).encode("utf-8"))

        dev_v2, plg_v2 = self._make_device("V2-Device", mode=0)
        dev_v2.install_plugin("legacy_plg", "Legacy Plugin", version="1.0.0", enabled=False)
        with dev_v2.active():
            plg_v2._sync_incremental(manual=True)
            # v1 enabled=True was migrated into v2 and applied locally!
            self.assertTrue(dev_v2.ctl.plugins["legacy_plg"].isEnabled())
            # v1 root files were NEVER modified or deleted!
            self.assertEqual((root_bkp / leg_zip_name).read_bytes(), leg_zip)
            self.assertEqual(json.loads((root_bkp / "sync-state.json").read_text("utf-8")), leg_sync)
            # list_all_snapshots shows v1 snapshot with legacy=True
            store = plg_v2._store(plg_v2._dav())
            snaps = store.list_all_snapshots()
            self.assertTrue(any(s["name"] == leg_zip_name and s["legacy"] for s in snaps))

    # ------------------------------------------------------------------
    # Scenario 15: Install/Update Failure Automatic Rollback & Min-Version Check
    # ------------------------------------------------------------------

    def test_15_install_failure_rollback_and_min_version_check(self) -> None:
        dev_a, plg_a = self._make_device("Phone-A", mode=0, client_version="13.2.0")
        orig_src = dev_a.install_plugin("fragile", "Fragile", version="1.0.0", enabled=True, settings={"ok": True}, body_extra="# good")
        staging = self.tmp / "staging_rb"
        staging.mkdir()

        with dev_a.active():
            host = self.mod.Host(plg_a._sha_cache)
            # 15a: Incompatible __min_version__ rejected BEFORE modifying disk
            incompat_src = _make_plugin_source("fragile", "Fragile", version="9.0.0", min_version="99.0.0")
            with self.assertRaises(self.mod.BackupError):
                host.update_plugin_transactional("fragile", incompat_src, str(staging))
            self.assertEqual((dev_a.plugins_dir / "fragile.plugin").read_bytes(), orig_src)
            self.assertTrue(dev_a.ctl.plugins["fragile"].isEnabled())

            # 15b: Engine succeeds writing new code, then settings write fails -> transactional rollback restores v1.0.0, settings, and enabled=True!
            new_src = _make_plugin_source("fragile", "Fragile", version="2.0.0", body_extra="# v2")
            dev_a.fail_settings_write_for.add("fragile")
            with self.assertRaises(Exception):
                host.update_plugin_transactional("fragile", new_src, str(staging), new_settings={"ok": False}, target_enabled=False)
            dev_a.fail_settings_write_for.discard("fragile")
            self.assertEqual((dev_a.plugins_dir / "fragile.plugin").read_bytes(), orig_src)
            self.assertEqual(dev_a.ctl.plugins["fragile"].getVersion(), "1.0.0")
            self.assertEqual(dev_a.settings_store["fragile"], {"ok": True})
            self.assertTrue(dev_a.ctl.plugins["fragile"].isEnabled())

            # 15c: Engine rejects new code directly -> rollback restores original enabled state
            dev_a.ctl.engine.fail_once_pids["fragile"] = "syntax error in plugin"
            with self.assertRaises(self.mod.BackupError):
                host.update_plugin_transactional("fragile", new_src, str(staging))
            self.assertEqual((dev_a.plugins_dir / "fragile.plugin").read_bytes(), orig_src)
            self.assertTrue(dev_a.ctl.plugins["fragile"].isEnabled())

    # ------------------------------------------------------------------
    # Scenario 16: Repeated Consecutive Syncs -> Zero Infinite Sync Loop
    # ------------------------------------------------------------------

    def test_16_no_infinite_sync_loop(self) -> None:
        dev_a, plg_a = self._make_device("Loop-A", mode=0)
        dev_b, plg_b = self._make_device("Loop-B", mode=0)
        dev_a.install_plugin("steady", "Steady", version="1.0.0", enabled=True, settings={"n": 42})

        with dev_a.active():
            plg_a._sync_incremental(manual=True)
        with dev_b.active():
            plg_b._sync_incremental(manual=True)

        # Clear HTTP log and run 5 consecutive alternating syncs -> ZERO writes to objects/events/manifests!
        with self.dav_srv.lock:
            self.dav_srv.request_log.clear()
        for _ in range(5):
            with dev_a.active():
                res_a = plg_a._sync_incremental(manual=True)
                self.assertEqual(res_a[0], self.mod._t("title_up_to_date"))
            with dev_b.active():
                res_b = plg_b._sync_incremental(manual=True)
                self.assertEqual(res_b[0], self.mod._t("title_up_to_date"))

        data_writes = [
            (m, p)
            for m, p, _ in self.dav_srv.request_log
            if m in ("PUT", "DELETE")
            and any(seg in p for seg in ("v2/objects/", "v2/events/", "v2/manifests/", "v2/revisions/"))
        ]
        self.assertEqual(data_writes, [], f"Expected zero writes on converged syncs, got {data_writes}")

    # ------------------------------------------------------------------
    # FlClash-Style Merge Restore vs Overwrite Restore & E2EE Sync Round-Trip
    # ------------------------------------------------------------------

    def test_18_flclash_merge_vs_overwrite_restore_and_e2ee_sync(self) -> None:
        dev_a, plg_a = self._make_device("Enc-A", mode=0, enc_pass="UltraSecretKey2026!")
        dev_b, plg_b = self._make_device("Enc-B", mode=0, enc_pass="UltraSecretKey2026!")
        dev_a.install_plugin("p_same", "Same", version="1.0.0", enabled=True, settings={"v": 1})
        dev_a.install_plugin("p_diff", "Diff", version="2.0.0", enabled=True, settings={"v": 2}, body_extra="# v2")
        dev_a.install_plugin("p_miss", "Miss", version="1.0.0", enabled=True, settings={"v": 3})

        # Encrypted sync from A -> verify cloud object actually starts with E2EE MAGIC header!
        with dev_a.active():
            plg_a._sync_incremental(manual=True)
            plg_a._backup()
            obj_files = list((self.dav_srv.dav_root / "AyuGram/Backups/v2/objects/code").glob("*.bin"))
            self.assertEqual(len(obj_files), 3)
            for f in obj_files:
                self.assertTrue(f.read_bytes().startswith(self.mod.MAGIC), "Cloud code object must be encrypted")

        # Device without passphrase gets clear error
        dev_no, plg_no = self._make_device("NoPass", mode=1, enc_pass="")
        with dev_no.active():
            res = plg_no._sync_incremental(manual=True)
            self.assertIn(self.mod._t("err_sync_enc_need_pass"), res[1])

        # Device B has older p_diff v1.0.0 and tests Merge Restore vs Overwrite Restore from encrypted .ayubak!
        dev_b.install_plugin("p_diff", "Diff", version="1.0.0", enabled=False, settings={"v": 0}, body_extra="# v1")
        with dev_b.active():
            store = plg_b._store(plg_b._dav())
            snap = store.list_all_snapshots()[0]
            self.assertTrue(snap["encrypted"])
            raw_enc, _ = plg_b._dav().get_bytes(snap["rel_path"])
            records = self.mod.parse_zip(self.mod.unseal(raw_enc, "UltraSecretKey2026!"))
            host = self.mod.Host(plg_b._sha_cache)

            # Merge Restore (allow_conflict=False): installs p_same & p_miss, SKIPS locally different p_diff!
            plan_merge = host.classify(records, allow_conflict_update=False)
            self.assertEqual(plan_merge["conflict"], ["p_diff"])
            plg_b._restore(records, plan_merge, allow_conflict=False)
            self.assertEqual(dev_b.ctl.plugins["p_diff"].getVersion(), "1.0.0")
            self.assertIn("p_miss", dev_b.ctl.plugins)

            # Overwrite Restore (allow_conflict=True): updates p_diff -> 2.0.0 and creates pre_restore local rollback!
            plan_over = host.classify(records, allow_conflict_update=True)
            self.assertEqual(plan_over["update"], ["p_diff"])
            plg_b._restore(records, plan_over, allow_conflict=True)
            self.assertEqual(dev_b.ctl.plugins["p_diff"].getVersion(), "2.0.0")
            self.assertGreaterEqual(len(self.mod.list_rollback_files(self.mod.private_root())), 1)

    # ------------------------------------------------------------------
    # Scenario 17: 120-Plugin Performance & Memory Benchmark
    # ------------------------------------------------------------------

    def test_17_benchmark_120_plugins_performance_and_memory(self) -> None:
        dev, plg = self._make_device("Bench-120", mode=0)
        count = 120
        for i in range(count):
            dev.install_plugin(
                f"bench_plg_{i:03d}",
                f"Bench Plugin {i}",
                version="1.0.0",
                enabled=(i % 3 != 0),
                settings={"idx": i, "label": f"item-{i}", "flag": (i % 2 == 0)},
                body_extra=f"# payload {'x' * 1024}\n",
            )

        tracemalloc.start()
        with dev.active():
            host = self.mod.Host(plg._sha_cache)
            t0 = time.perf_counter()
            s1 = host.scan_local_state()
            t_cold_scan = (time.perf_counter() - t0) * 1000.0

            t1 = time.perf_counter()
            s2 = host.scan_local_state()
            t_warm_scan = (time.perf_counter() - t1) * 1000.0

            self.assertEqual(len(s1), count)
            self.assertEqual(len(s2), count)

            t2 = time.perf_counter()
            recs, warns = host.capture()
            zbytes, _ = self.mod.build_zip(recs, warns, device_id=plg._device_id(), device_name="Bench-120")
            t_zip_build = (time.perf_counter() - t2) * 1000.0

            t3 = time.perf_counter()
            parsed = self.mod.parse_zip(zbytes)
            t_zip_parse = (time.perf_counter() - t3) * 1000.0
            self.assertEqual(len(parsed), count)

            t4 = time.perf_counter()
            plg._sync_incremental(manual=True)
            t_initial_sync = (time.perf_counter() - t4) * 1000.0

            # Warm no-op sync (must hit SHA stat cache & perform zero object uploads!)
            with self.dav_srv.lock:
                self.dav_srv.request_log.clear()
            t5 = time.perf_counter()
            res_noop = plg._sync_incremental(manual=True)
            t_noop_sync = (time.perf_counter() - t5) * 1000.0
            self.assertEqual(res_noop[0], self.mod._t("title_up_to_date"))

        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peak_mb = peak_bytes / (1024.0 * 1024.0)

        print(
            f"\n[BENCH 120 PLUGINS] cold_scan={t_cold_scan:.1f}ms warm_scan={t_warm_scan:.1f}ms "
            f"zip_build={t_zip_build:.1f}ms zip_parse={t_zip_parse:.1f}ms "
            f"initial_sync={t_initial_sync:.1f}ms noop_sync={t_noop_sync:.1f}ms "
            f"zip_size={len(zbytes)}B peak_mem={peak_mb:.2f}MiB"
        )
        # Generous CI-safe upper bounds to catch real regressions
        self.assertLess(t_warm_scan, 500.0)
        self.assertLess(t_noop_sync, 1000.0)
        self.assertLess(peak_mb, 64.0)

    # ------------------------------------------------------------------
    # Scenario 19: Real-Device Bug Regression — Updated Same-ID Plugin (Translator v1.8.0 -> v1.8.1)
    # ------------------------------------------------------------------

    def test_19_updated_same_id_translator_overwrite_and_strict_client_fallback(self) -> None:
        # Main device has updated Translator v1.8.1 by "@luvztroy + Wuzhenshi"
        dev_new, plg_new = self._make_device("Main-New", mode=0)
        dev_new.install_plugin(
            "Translator",
            "好用的AI翻译",
            version="1.8.1",
            enabled=True,
            settings={"provider": 3, "model": "gpt-4o"},
            body_extra="# new v1.8.1 code",
            author="@luvztroy + Wuzhenshi",
        )
        with dev_new.active():
            plg_new._backup()

        # Target phone already has OLD Translator v1.8.0 ("AI翻译" by "@luvztroy + AI mod")
        # AND simulate a strict client whose loadPluginFromFile rejects already-installed IDs until deletePlugin runs!
        dev_old, plg_old = self._make_device("Old-Target", mode=0)
        dev_old.install_plugin(
            "Translator",
            "AI翻译",
            version="1.8.0",
            enabled=True,
            settings={"provider": 0, "local_pref": "keep"},
            body_extra="# old v1.8.0 code",
            author="@luvztroy + AI mod",
        )
        dev_old.ctl.engine.reject_existing = True

        with dev_old.active():
            store = plg_old._store(plg_old._dav())
            snap = store.list_all_snapshots()[0]
            raw, _ = plg_old._dav().get_bytes(snap["rel_path"])
            records = self.mod.parse_zip(raw)
            host = self.mod.Host(plg_old._sha_cache)

            # Preview tag clearly shows version transition AND backup author!
            tag = plg_old._format_plugin_tag("Translator", records, host, host.map())
            self.assertIn("1.8.0→1.8.1", tag)
            self.assertIn("@luvztroy + Wuzhenshi", tag)

            # Overwrite Restore (primary option) updates Translator cleanly via deletePlugin fallback,
            # updates name/version/author/settings/enabled, and calls notifyPluginsChanged!
            plan = host.classify(records, allow_conflict_update=True)
            self.assertEqual(plan["update"], ["Translator"])
            title, summary = plg_old._restore(records, plan, allow_conflict=True)
            self.assertEqual(title, self.mod._t("title_restore_done"))
            self.assertEqual(dev_old.ctl.plugins["Translator"].getName(), "好用的AI翻译")
            self.assertEqual(dev_old.ctl.plugins["Translator"].getVersion(), "1.8.1")
            self.assertEqual(dev_old.ctl.plugins["Translator"].getAuthor(), "@luvztroy + Wuzhenshi")
            self.assertEqual(dev_old.settings_store["Translator"], {"provider": 3, "model": "gpt-4o"})
            self.assertTrue(dev_old.ctl.plugins["Translator"].isEnabled())
            self.assertGreaterEqual(dev_old.ctl.notify_count, 1)


if __name__ == "__main__":
    unittest.main()
