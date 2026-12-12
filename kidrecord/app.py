"""육아 기록 서비스 서버 데모 (FastAPI + SQLite).

확인하는 것
- 보호자 동의를 항목별로 저장
- 아이 프로필 계정당 최대 3명
- 사진 위치정보 제거 후 비공개 저장, 서명 URL로만 조회
- AI 동시는 서버에서만 생성, 무료 사용자는 하루 생성 횟수 제한
- 엄마·아빠 녹음 각 1개, 다시 올리면 교체
- 추측할 수 없는 공유 링크와 해제
- 다른 사람 기록 접근 차단
- 탈퇴 시 사진·글·녹음 일괄 삭제

로그인은 데모라 X-User 헤더로 대신한다. 실제 서비스에서는 카카오 로그인 후 서버가 발급한 세션으로 바꾼다.
"""
from __future__ import annotations

import html
import os
import secrets
import sqlite3
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

from .media import clean_photo, signed_url, verify
from .poem import FakeGenerator, PoemGenerator, months_between

FREE_DAILY_LIMIT = 3
MAX_CHILDREN = 3
CONSENT_ITEMS = ("terms", "privacy", "guardian_child_info")
AUDIO_TYPES = {"audio/mp4": "m4a", "audio/aac": "aac", "audio/x-m4a": "m4a", "audio/mpeg": "mp3", "audio/wav": "wav"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, paid INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS consents(user_id TEXT, item TEXT, agreed INTEGER, at TEXT);
CREATE TABLE IF NOT EXISTS children(id TEXT PRIMARY KEY, user_id TEXT, name TEXT, nickname TEXT, born_ym TEXT);
CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY, user_id TEXT, child_id TEXT, memo TEXT, child_said TEXT,
  special INTEGER, photo_file TEXT, poem TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS recordings(record_id TEXT, role TEXT, file TEXT, PRIMARY KEY(record_id, role));
CREATE TABLE IF NOT EXISTS shares(token TEXT PRIMARY KEY, record_id TEXT, revoked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS gen_log(user_id TEXT, day TEXT, record_id TEXT, at TEXT);
"""


def create_app(data_dir: str | Path, secret: bytes | None = None, generator: PoemGenerator | None = None,
               today=lambda: date.today()) -> FastAPI:
    data_dir = Path(data_dir)
    store = data_dir / "private"   # 정적 경로로 공개하지 않는 폴더
    store.mkdir(parents=True, exist_ok=True)
    secret = secret or os.environ.get("MEDIA_SECRET", "").encode() or secrets.token_bytes(32)
    gen = generator or FakeGenerator()
    db = sqlite3.connect(data_dir / "demo.db", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    app = FastAPI(title="육아 기록 서버 데모")

    def now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def user(x_user: str | None) -> str:
        if not x_user:
            raise HTTPException(401, "로그인이 필요합니다")
        db.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (x_user,))
        return x_user

    def require_consent(uid: str) -> None:
        rows = db.execute(
            "SELECT item, agreed FROM consents WHERE user_id=? ORDER BY at", (uid,)).fetchall()
        latest = {r["item"]: r["agreed"] for r in rows}
        if not all(latest.get(i) == 1 for i in CONSENT_ITEMS):
            raise HTTPException(403, "필수 동의가 필요합니다")

    def own_record(uid: str, rid: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM records WHERE id=?", (rid,)).fetchone()
        if row is None or row["user_id"] != uid:
            raise HTTPException(404, "기록이 없습니다")  # 남의 기록은 존재 여부도 알려주지 않는다
        return row

    @app.post("/consents")
    def consents(items: dict[str, bool], x_user: str | None = Header(None)):
        uid = user(x_user)
        for item in CONSENT_ITEMS:
            if item in items:
                db.execute("INSERT INTO consents VALUES(?,?,?,?)", (uid, item, int(items[item]), now()))
        db.commit()
        return {"saved": [i for i in CONSENT_ITEMS if i in items]}

    @app.post("/children", status_code=201)
    def add_child(body: dict[str, str], x_user: str | None = Header(None)):
        uid = user(x_user)
        require_consent(uid)
        n = db.execute("SELECT COUNT(*) FROM children WHERE user_id=?", (uid,)).fetchone()[0]
        if n >= MAX_CHILDREN:
            raise HTTPException(409, f"아이는 최대 {MAX_CHILDREN}명까지 등록할 수 있습니다")
        cid = uuid.uuid4().hex
        db.execute("INSERT INTO children VALUES(?,?,?,?,?)",
                   (cid, uid, body["name"], body.get("nickname") or body["name"], body["born_ym"]))
        db.commit()
        return {"id": cid}

    @app.post("/records", status_code=201)
    async def add_record(child_id: str = Form(...), memo: str = Form(...), child_said: str = Form(""),
                         special: bool = Form(False), photo: UploadFile = File(...),
                         x_user: str | None = Header(None)):
        uid = user(x_user)
        require_consent(uid)
        child = db.execute("SELECT * FROM children WHERE id=? AND user_id=?", (child_id, uid)).fetchone()
        if child is None:
            raise HTTPException(404, "아이 정보가 없습니다")
        try:
            cleaned = clean_photo(await photo.read())
        except Exception:
            raise HTTPException(400, "사진을 읽을 수 없습니다")
        fid = f"{uuid.uuid4().hex}.jpg"
        (store / fid).write_bytes(cleaned)
        rid = uuid.uuid4().hex
        db.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?)",
                   (rid, uid, child_id, memo, child_said, int(special), fid, None, now()))
        db.commit()
        return {"id": rid, "photo_url": signed_url(secret, fid)}

    @app.post("/records/{rid}/poem")
    def make_poem(rid: str, x_user: str | None = Header(None)):
        uid = user(x_user)
        rec = own_record(uid, rid)
        day = today().isoformat()
        paid = db.execute("SELECT paid FROM users WHERE id=?", (uid,)).fetchone()["paid"]
        used = db.execute("SELECT COUNT(*) FROM gen_log WHERE user_id=? AND day=?", (uid, day)).fetchone()[0]
        if not paid and used >= FREE_DAILY_LIMIT:
            raise HTTPException(429, f"무료 이용은 하루 {FREE_DAILY_LIMIT}번까지입니다")
        child = db.execute("SELECT * FROM children WHERE id=?", (rec["child_id"],)).fetchone()
        poem = gen.generate(child_nickname=child["nickname"], months=months_between(child["born_ym"], day[:7]),
                            memo=rec["memo"], child_said=rec["child_said"], special=bool(rec["special"]))
        db.execute("UPDATE records SET poem=? WHERE id=?", (poem, rid))
        db.execute("INSERT INTO gen_log VALUES(?,?,?,?)", (uid, day, rid, now()))
        db.commit()
        return {"poem": poem, "used_today": used + 1}

    @app.put("/records/{rid}/recordings/{role}")
    async def put_recording(rid: str, role: str, audio: UploadFile = File(...), x_user: str | None = Header(None)):
        uid = user(x_user)
        own_record(uid, rid)
        if role not in ("mom", "dad"):
            raise HTTPException(400, "role은 mom 또는 dad")
        ext = AUDIO_TYPES.get(audio.content_type or "")
        if not ext:
            raise HTTPException(415, "지원하지 않는 음성 형식")
        old = db.execute("SELECT file FROM recordings WHERE record_id=? AND role=?", (rid, role)).fetchone()
        fid = f"{uuid.uuid4().hex}.{ext}"
        (store / fid).write_bytes(await audio.read())
        db.execute("INSERT OR REPLACE INTO recordings VALUES(?,?,?)", (rid, role, fid))
        db.commit()
        if old:
            (store / old["file"]).unlink(missing_ok=True)  # 다시 녹음하면 이전 파일은 지운다
        return {"role": role, "url": signed_url(secret, fid)}

    @app.post("/records/{rid}/share")
    def share(rid: str, x_user: str | None = Header(None)):
        uid = user(x_user)
        own_record(uid, rid)
        token = secrets.token_urlsafe(24)  # 추측할 수 없는 192비트 토큰
        db.execute("INSERT INTO shares(token, record_id) VALUES(?,?)", (token, rid))
        db.commit()
        return {"url": f"/s/{token}"}

    @app.delete("/records/{rid}/share")
    def unshare(rid: str, x_user: str | None = Header(None)):
        uid = user(x_user)
        own_record(uid, rid)
        n = db.execute("UPDATE shares SET revoked=1 WHERE record_id=? AND revoked=0", (rid,)).rowcount
        db.commit()
        return {"revoked": n}

    @app.get("/s/{token}", response_class=HTMLResponse)
    def shared_page(token: str):
        sh = db.execute("SELECT * FROM shares WHERE token=? AND revoked=0", (token,)).fetchone()
        if sh is None:
            raise HTTPException(404, "공유가 해제되었거나 없는 링크입니다")
        rec = db.execute("SELECT * FROM records WHERE id=?", (sh["record_id"],)).fetchone()
        recs = db.execute("SELECT role, file FROM recordings WHERE record_id=?", (rec["id"],)).fetchall()
        audio = "".join(f"<p>{'엄마' if r['role'] == 'mom' else '아빠'}<br><audio controls src='{signed_url(secret, r['file'])}'></audio></p>"
                        for r in recs)
        poem = html.escape(rec["poem"] or "").replace("\n", "<br>")
        return (f"<!doctype html><meta charset='utf-8'><meta name='robots' content='noindex'>"
                f"<img src='{signed_url(secret, rec['photo_file'])}' style='max-width:100%'><p>{poem}</p>{audio}")

    @app.get("/media/{fid}")
    def media(fid: str, exp: int, sig: str):
        if "/" in fid or ".." in fid or not verify(secret, fid, exp, sig):
            raise HTTPException(403, "만료되었거나 잘못된 주소입니다")
        path = store / fid
        if not path.exists():
            raise HTTPException(404)
        media_type = "image/jpeg" if fid.endswith(".jpg") else "audio/mp4"
        return Response(path.read_bytes(), media_type=media_type, headers={"Cache-Control": "private, max-age=60"})

    @app.post("/admin/upgrade/{uid}")
    def mark_paid(uid: str, x_admin: str | None = Header(None)):
        # 실제 서비스에서는 토스페이먼츠 승인 결과를 서버에서 검증한 뒤 이 상태를 바꾼다.
        if x_admin != os.environ.get("ADMIN_TOKEN", "demo-admin"):
            raise HTTPException(403)
        db.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
        db.execute("UPDATE users SET paid=1 WHERE id=?", (uid,))
        db.commit()
        return {"paid": True}

    @app.delete("/account")
    def delete_account(x_user: str | None = Header(None)):
        uid = user(x_user)
        rids = [r["id"] for r in db.execute("SELECT id FROM records WHERE user_id=?", (uid,))]
        files = [r["photo_file"] for r in db.execute("SELECT photo_file FROM records WHERE user_id=?", (uid,))]
        for rid in rids:
            files += [r["file"] for r in db.execute("SELECT file FROM recordings WHERE record_id=?", (rid,))]
            db.execute("DELETE FROM recordings WHERE record_id=?", (rid,))
            db.execute("DELETE FROM shares WHERE record_id=?", (rid,))
        for table in ("records", "children", "consents", "gen_log", "users"):
            col = "id" if table == "users" else "user_id"
            db.execute(f"DELETE FROM {table} WHERE {col}=?", (uid,))
        db.commit()
        for f in files:
            (store / f).unlink(missing_ok=True)
        return {"deleted_files": len(files), "deleted_records": len(rids)}

    return app


app = create_app(os.environ.get("DATA_DIR", "./data"))
