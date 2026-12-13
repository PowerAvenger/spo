"""Compatibilidad para las cookies cifradas del acceso.

Conserva el mismo formato que ``streamlit_cookies_manager`` para que los
nicks ya almacenados en el navegador sigan funcionando, pero evita el
decorador ``st.cache`` que la dependencia dejó obsoleto.
"""

import base64
import importlib.util
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import MutableMapping, Optional, Tuple
from urllib.parse import unquote

import streamlit as st
from cryptography import fernet
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from streamlit.components.v1 import components


_package_spec = importlib.util.find_spec("streamlit_cookies_manager")
if _package_spec is None or _package_spec.submodule_search_locations is None:
    raise ImportError("No se encontró la dependencia streamlit-cookies-manager.")

_component_build_path = Path(
    next(iter(_package_spec.submodule_search_locations))
) / "build"
_component_func = components.declare_component(
    "CookieManager.sync_cookies",
    path=str(_component_build_path),
)


class CookieManager(MutableMapping[str, str]):
    """Acceso al componente de cookies sin importar su módulo obsoleto."""

    def __init__(self, *, path: str = None, prefix: str = ""):
        self._queue = st.session_state.setdefault("CookieManager.queue", {})
        self._prefix = prefix
        raw_cookie = self._run_component(
            save_only=False, key="CookieManager.sync_cookies"
        )
        self._cookies = parse_cookies(raw_cookie) if raw_cookie is not None else None
        if self._cookies is not None:
            self._clean_queue()
        self._default_expiry = datetime.now() + timedelta(days=365)
        self._path = path if path is not None else "/"

    def ready(self) -> bool:
        return self._cookies is not None

    def save(self):
        if self._queue:
            self._run_component(
                save_only=True, key="CookieManager.sync_cookies.save"
            )

    def _run_component(self, save_only: bool, key: str):
        queue = {self._prefix + k: v for k, v in self._queue.items()}
        return _component_func(queue=queue, saveOnly=save_only, key=key)

    def _clean_queue(self):
        for name, spec in list(self._queue.items()):
            if self._cookies.get(self._prefix + name) == spec["value"]:
                del self._queue[name]

    def __getitem__(self, key: str) -> str:
        return self._get_cookies()[key]

    def __iter__(self):
        return iter(self._get_cookies())

    def __len__(self) -> int:
        return len(self._get_cookies())

    def __setitem__(self, key: str, value: str) -> None:
        if self._cookies.get(key) != value:
            self._queue[key] = {
                "value": value,
                "expires_at": self._default_expiry.isoformat(),
                "path": self._path,
            }

    def __delitem__(self, key: str) -> None:
        if key in self._cookies:
            self._queue[key] = {"value": None, "path": self._path}

    def _get_cookies(self):
        if self._cookies is None:
            raise RuntimeError("Las cookies aún no están disponibles.")
        cookies = {
            key[len(self._prefix):]: value
            for key, value in self._cookies.items()
            if key.startswith(self._prefix)
        }
        for name, spec in self._queue.items():
            if spec["value"] is None:
                cookies.pop(name, None)
            else:
                cookies[name] = spec["value"]
        return cookies


def parse_cookies(raw_cookie: str) -> dict[str, str]:
    cookies = {}
    for part in raw_cookie.split(";"):
        part = part.strip()
        if part:
            name, value = part.split("=", 1)
            cookies[unquote(name)] = unquote(value)
    return cookies


@st.cache_data(show_spinner=False)
def key_from_parameters(salt: bytes, iterations: int, password: str) -> bytes:
    """Obtiene de forma estable la clave Fernet de la cookie cifrada."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


class EncryptedCookieManager(MutableMapping[str, str]):
    """Versión compatible de la clase usada hasta ahora en el login."""

    def __init__(
        self,
        *,
        password: str,
        path: str = None,
        prefix: str = "",
        key_params_cookie: str = "EncryptedCookieManager.key_params",
        ignore_broken: bool = True,
    ):
        self._cookie_manager = CookieManager(path=path, prefix=prefix)
        self._fernet: Optional[Fernet] = None
        self._key_params_cookie = key_params_cookie
        self._password = password
        self._ignore_broken = ignore_broken

    def ready(self) -> bool:
        return self._cookie_manager.ready()

    def save(self):
        return self._cookie_manager.save()

    def _setup_fernet(self):
        if self._fernet is not None:
            return
        key_params = self._get_key_params() or self._initialize_new_key_params()
        salt, iterations, _ = key_params
        self._fernet = Fernet(key_from_parameters(salt, iterations, self._password))

    def _get_key_params(self) -> Optional[Tuple[bytes, int, bytes]]:
        raw_key_params = self._cookie_manager.get(self._key_params_cookie)
        if not raw_key_params:
            return None
        try:
            raw_salt, raw_iterations, raw_magic = raw_key_params.split(":")
            return (
                base64.b64decode(raw_salt),
                int(raw_iterations),
                base64.b64decode(raw_magic),
            )
        except (ValueError, TypeError):
            return None

    def _initialize_new_key_params(self) -> Tuple[bytes, int, bytes]:
        salt = os.urandom(16)
        iterations = 390000
        magic = os.urandom(16)
        self._cookie_manager[self._key_params_cookie] = b":".join(
            [
                base64.b64encode(salt),
                str(iterations).encode("ascii"),
                base64.b64encode(magic),
            ]
        ).decode("ascii")
        return salt, iterations, magic

    def __getitem__(self, key: str) -> str:
        try:
            self._setup_fernet()
            return self._fernet.decrypt(
                self._cookie_manager[key].encode("utf-8")
            ).decode("utf-8")
        except fernet.InvalidToken:
            if self._ignore_broken:
                return None
            raise

    def __iter__(self):
        return iter(self._cookie_manager)

    def __len__(self) -> int:
        return len(self._cookie_manager)

    def __setitem__(self, key: str, value: str) -> None:
        self._setup_fernet()
        self._cookie_manager[key] = self._fernet.encrypt(
            value.encode("utf-8")
        ).decode("utf-8")

    def __delitem__(self, key: str) -> None:
        del self._cookie_manager[key]
