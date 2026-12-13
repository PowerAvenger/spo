"""Compatibilidad para las cookies cifradas del acceso.

Conserva el mismo formato que ``streamlit_cookies_manager`` para que los
nicks ya almacenados en el navegador sigan funcionando, pero evita el
decorador ``st.cache`` que la dependencia dejó obsoleto.
"""

import base64
import os
from typing import MutableMapping, Optional, Tuple

import streamlit as st
from cryptography import fernet
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from streamlit_cookies_manager import CookieManager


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
