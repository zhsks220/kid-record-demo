"""사진 처리와 서명 URL.

- 사진은 다시 인코딩해서 위치정보(EXIF)를 포함한 메타데이터를 모두 버리고, 긴 변 기준으로 줄여 저장한다.
- 저장 폴더는 정적 경로로 공개하지 않는다. 파일은 만료 시간이 있는 서명 URL로만 내려준다.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import time

from PIL import Image, ImageOps

MAX_SIDE = 1600


def clean_photo(raw: bytes) -> bytes:
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)  # 회전 정보는 픽셀에 반영한 뒤 메타데이터는 버린다
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=82)  # exif 인자를 넘기지 않으므로 메타데이터가 남지 않는다
    return out.getvalue()


def sign(secret: bytes, file_id: str, expires: int) -> str:
    msg = f"{file_id}:{expires}".encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def signed_url(secret: bytes, file_id: str, ttl: int = 600, now: float | None = None) -> str:
    expires = int((now or time.time()) + ttl)
    return f"/media/{file_id}?exp={expires}&sig={sign(secret, file_id, expires)}"


def verify(secret: bytes, file_id: str, expires: int, sig: str, now: float | None = None) -> bool:
    if expires < int(now or time.time()):
        return False
    return hmac.compare_digest(sign(secret, file_id, expires), sig)
