import io
from datetime import date

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from kidrecord.app import create_app

A = {"X-User": "parent-a"}
B = {"X-User": "parent-b"}


def jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (2400, 1800), (200, 180, 160))
    exif = Image.Exif()
    exif[0x0112] = 6            # 회전 정보
    exif[0x8825] = {2: (37.0, 32.0, 0.0)}  # GPS 정보(가상)
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


@pytest.fixture
def env(tmp_path):
    app = create_app(tmp_path, secret=b"test-secret", today=lambda: date(2026, 12, 12))
    c = TestClient(app)
    for h in (A, B):
        c.post("/consents", json={"terms": True, "privacy": True, "guardian_child_info": True}, headers=h)
    return c, tmp_path / "private"


def child(c, h=A):
    return c.post("/children", json={"name": "가상아이", "nickname": "콩이", "born_ym": "2025-03"}, headers=h).json()["id"]


def record(c, cid, h=A, special=False):
    r = c.post("/records", headers=h,
               data={"child_id": cid, "memo": "처음으로 박수를 쳤다", "child_said": "짝짝", "special": str(special).lower()},
               files={"photo": ("p.jpg", jpeg_with_gps(), "image/jpeg")})
    assert r.status_code == 201, r.text
    return r.json()


def test_consent_required(tmp_path):
    c = TestClient(create_app(tmp_path, secret=b"s"))
    r = c.post("/children", json={"name": "x", "born_ym": "2025-01"}, headers=A)
    assert r.status_code == 403
    c.post("/consents", json={"terms": True, "privacy": True}, headers=A)  # 보호자 동의 빠짐
    assert c.post("/children", json={"name": "x", "born_ym": "2025-01"}, headers=A).status_code == 403


def test_child_limit(env):
    c, _ = env
    for _ in range(3):
        child(c)
    r = c.post("/children", json={"name": "넷째", "born_ym": "2026-01"}, headers=A)
    assert r.status_code == 409


def test_photo_exif_removed_and_resized(env):
    c, store = env
    rec = record(c, child(c))
    url = rec["photo_url"]
    img = Image.open(io.BytesIO(c.get(url).content))
    assert max(img.size) <= 1600
    assert len(img.getexif()) == 0
    assert img.size[0] < img.size[1]  # 회전 정보를 적용한 뒤 저장


def test_media_requires_valid_signature(env):
    c, _ = env
    url = record(c, child(c))["photo_url"]
    fid = url.split("?")[0].rsplit("/", 1)[1]
    assert c.get(f"/media/{fid}?exp=9999999999&sig=bad").status_code == 403
    assert c.get(f"/media/{fid}?exp=1&sig=bad").status_code == 403


def test_expired_signature(env, monkeypatch):
    c, _ = env
    from kidrecord import media
    url = record(c, child(c))["photo_url"]
    real = media.time.time
    monkeypatch.setattr(media.time, "time", lambda: real() + 3600)
    assert c.get(url).status_code == 403


def test_free_daily_limit_and_paid(env):
    c, _ = env
    rid = record(c, child(c))["id"]
    for i in range(3):
        r = c.post(f"/records/{rid}/poem", headers=A)
        assert r.status_code == 200 and "콩이" in r.json()["poem"]
    assert c.post(f"/records/{rid}/poem", headers=A).status_code == 429
    c.post("/admin/upgrade/parent-a", headers={"X-Admin": "demo-admin"})
    assert c.post(f"/records/{rid}/poem", headers=A).status_code == 200


def test_special_moment_story(env):
    c, _ = env
    rid = record(c, child(c), special=True)["id"]
    assert "동화" in c.post(f"/records/{rid}/poem", headers=A).json()["poem"]


def test_recording_replaced(env):
    c, store = env
    rid = record(c, child(c))["id"]
    c.put(f"/records/{rid}/recordings/mom", headers=A, files={"audio": ("a.m4a", b"first", "audio/mp4")})
    before = set(p.name for p in store.iterdir())
    c.put(f"/records/{rid}/recordings/mom", headers=A, files={"audio": ("a.m4a", b"second", "audio/mp4")})
    after = set(p.name for p in store.iterdir())
    assert len(after) == len(before)  # 이전 녹음은 지워짐
    bad = c.put(f"/records/{rid}/recordings/mom", headers=A, files={"audio": ("a.exe", b"x", "application/octet-stream")})
    assert bad.status_code == 415


def test_share_and_revoke(env):
    c, _ = env
    rid = record(c, child(c))["id"]
    c.post(f"/records/{rid}/poem", headers=A)
    c.put(f"/records/{rid}/recordings/dad", headers=A, files={"audio": ("d.m4a", b"dad", "audio/mp4")})
    link = c.post(f"/records/{rid}/share", headers=A).json()["url"]
    page = c.get(link)
    assert page.status_code == 200 and "<audio" in page.text and "noindex" in page.text
    assert len(link.rsplit("/", 1)[1]) >= 32
    c.delete(f"/records/{rid}/share", headers=A)
    assert c.get(link).status_code == 404


def test_other_user_cannot_touch_record(env):
    c, _ = env
    rid = record(c, child(c))["id"]
    assert c.post(f"/records/{rid}/poem", headers=B).status_code == 404
    assert c.post(f"/records/{rid}/share", headers=B).status_code == 404
    other_child = child(c, B)
    r = c.post("/records", headers=A, data={"child_id": other_child, "memo": "x"},
               files={"photo": ("p.jpg", jpeg_with_gps(), "image/jpeg")})
    assert r.status_code == 404


def test_account_delete_removes_everything(env):
    c, store = env
    rid = record(c, child(c))["id"]
    c.put(f"/records/{rid}/recordings/mom", headers=A, files={"audio": ("a.m4a", b"m", "audio/mp4")})
    link = c.post(f"/records/{rid}/share", headers=A).json()["url"]
    b_rid = record(c, child(c, B), h=B)["id"]
    r = c.delete("/account", headers=A).json()
    assert r["deleted_files"] == 2
    assert len(list(store.iterdir())) == 1  # B의 사진만 남음
    assert c.get(link).status_code == 404
    assert c.post(f"/records/{b_rid}/poem", headers=B).status_code == 200
