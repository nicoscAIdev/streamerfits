"""Cliente mínimo de la API oficial de Kick.

No reintenta ni duerme: ante un fallo lanza KickError y el monitor decide cuándo
volver a consultar.
"""

import time
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

API = "https://api.kick.com/public/v1"
TOKEN_URL = "https://id.kick.com/oauth/token"
MAX_IMAGE_BYTES = 15 * 1024 * 1024


class KickError(Exception):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class KickAuthError(KickError):
    """Credenciales rechazadas: reintentar no sirve."""


@dataclass(frozen=True)
class Livestream:
    id: str
    title: str
    category: str | None
    started_at: datetime | None
    thumbnail: str | None


@dataclass(frozen=True)
class Thumbnail:
    content: bytes
    headers: httpx.Headers


class KickClient:
    def __init__(self, client_id: str, client_secret: str, transport: httpx.BaseTransport | None = None):
        self._credentials = (client_id, client_secret)
        self._http = httpx.Client(timeout=20, transport=transport)
        self._token: str | None = None
        self._token_expires = 0.0

    def get_user_id(self, slug: str) -> int:
        data = self._get("/channels", {"slug": slug})
        for channel in data:
            if str(channel.get("slug", "")).lower() == slug.lower():
                return int(channel["broadcaster_user_id"])
        raise KickError(f"Kick no devolvió el canal {slug!r}")

    def get_livestream(self, user_id: int) -> Livestream | None:
        """Directo activo, o None solo si Kick confirma que no hay ninguno."""
        for item in self._get("/users/livestreams", {"user_id": user_id}):
            try:
                if int(item["broadcaster_user"]["id"]) != user_id:
                    continue
                return Livestream(
                    id=str(item["id"]),
                    title=item.get("title") or "",
                    category=(item.get("category") or {}).get("name"),
                    started_at=_parse_time(item.get("started_at")),
                    thumbnail=item.get("thumbnail") or None,
                )
            except (KeyError, TypeError, ValueError, AttributeError) as e:
                raise KickError(f"Directo con formato inesperado: {e!r}") from e
        return None

    def download_thumbnail(self, url: str) -> Thumbnail:
        # La URL se usa tal cual (Kick rechaza parámetros desconocidos) y sin token.
        if not url.startswith("https://"):
            raise KickError(f"URL de miniatura inesperada: {url!r}")
        try:
            with self._http.stream("GET", url, follow_redirects=True) as response:
                _check(response)
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > MAX_IMAGE_BYTES:
                        raise KickError("La miniatura supera el tamaño máximo")
                return Thumbnail(bytes(body), response.headers)
        except httpx.HTTPError as e:
            raise KickError(f"Error de red al bajar la miniatura: {e!r}") from e

    def _get(self, path: str, params: dict) -> list[dict]:
        try:
            response = self._authorized_get(path, params)
            if response.status_code == 401:  # token revocado antes de expirar
                self._token = None
                response = self._authorized_get(path, params)
        except httpx.HTTPError as e:
            raise KickError(f"Error de red con Kick: {e!r}") from e
        if response.status_code == 401:
            raise KickAuthError("Kick rechazó un token recién emitido")
        _check(response)
        try:
            data = response.json()["data"]
        except (ValueError, KeyError, TypeError) as e:
            raise KickError("Respuesta de Kick con formato inesperado") from e
        if data is None:
            return []
        if not isinstance(data, list):
            raise KickError("Respuesta de Kick con formato inesperado")
        return data

    def _authorized_get(self, path: str, params: dict) -> httpx.Response:
        if self._token is None or time.monotonic() >= self._token_expires:
            self._refresh_token()
        return self._http.get(API + path, params=params, headers={"Authorization": f"Bearer {self._token}"})

    def _refresh_token(self) -> None:
        client_id, client_secret = self._credentials
        response = self._http.post(
            TOKEN_URL,
            data={"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret},
        )
        if response.status_code in (400, 401, 403):
            raise KickAuthError(f"Kick rechazó las credenciales (HTTP {response.status_code})")
        _check(response)
        try:
            payload = response.json()
            self._token = payload["access_token"]
            self._token_expires = time.monotonic() + max(0.0, float(payload["expires_in"]) - 60)
        except (ValueError, KeyError, TypeError) as e:
            raise KickError("Respuesta de token con formato inesperado") from e


def _check(response: httpx.Response) -> None:
    if response.is_success:
        return
    retry_after = response.headers.get("retry-after", "")
    raise KickError(
        f"HTTP {response.status_code} de {response.url.host}{response.url.path}",
        retry_after=float(retry_after) if retry_after.isdigit() else None,
    )


def _parse_time(value: str | None) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
