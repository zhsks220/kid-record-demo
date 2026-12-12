# 육아 기록 서비스 서버 데모

> 직접 제작한 데모/샘플 프로젝트입니다. 실제 고객사 서비스가 아니며, 테스트에 쓰는 아이 이름·사진·녹음은 모두 가상 데이터입니다.

부모가 아이 사진과 메모를 남기면 AI가 짧은 동시를 만들어 주고, 엄마·아빠 목소리 녹음을 붙여 가족에게 링크로 공유하는 서비스를 가정하고, **서버 쪽에서 실수하기 쉬운 부분**만 먼저 구현해 테스트로 확인한 저장소입니다.

## 확인하는 것

| 항목 | 구현 | 테스트 |
| --- | --- | --- |
| 보호자 동의 | 이용약관·개인정보·아이 정보 동의를 항목별로 시간과 함께 저장, 셋 다 없으면 기록 불가 | `test_consent_required` |
| 아이 프로필 | 계정당 최대 3명 | `test_child_limit` |
| 사진 | 회전 정보 반영 후 다시 인코딩해 위치정보(EXIF) 제거, 긴 변 1600px로 축소 | `test_photo_exif_removed_and_resized` |
| 비공개 저장 | 저장 폴더는 공개 경로가 아님, 10분짜리 서명 URL로만 조회 | `test_media_requires_valid_signature`, `test_expired_signature` |
| AI 동시 | 서버에서만 생성(키는 서버 환경변수), 무료 하루 3회 제한, 이용권 사용자는 제한 없음 | `test_free_daily_limit_and_paid` |
| 특별한 순간 | 특별한 날 표시 시 짧은 동화 형식 | `test_special_moment_story` |
| 부모 녹음 | 엄마·아빠 각 1개, 다시 올리면 이전 파일 삭제 후 교체, 허용한 음성 형식만 | `test_recording_replaced` |
| 공유 링크 | 192비트 무작위 토큰, 검색 노출 차단, 해제하면 즉시 404 | `test_share_and_revoke` |
| 권한 | 다른 사람 기록·아이에는 존재 여부도 알려주지 않음(404) | `test_other_user_cannot_touch_record` |
| 탈퇴 | 사진·녹음 파일, 기록, 동의 이력, 공유 링크 일괄 삭제 | `test_account_delete_removes_everything` |

## 실행

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q          # 11 passed
uvicorn kidrecord.app:app --reload   # http://127.0.0.1:8000/docs
```

데모 로그인은 `X-User` 헤더로 대신합니다.

## 이 데모에 없는 것

- 카카오 로그인, 토스페이먼츠 결제 연동(이용권 상태는 관리자 API로만 바꿈), 실제 AI API 호출(규칙 기반 가짜 생성기 사용)
- 모바일 앱 화면과 iOS/Android 녹음 UI
- 관리자 화면

실제 서비스에서는 위 항목을 붙이고, 결제는 승인 결과를 서버에서 다시 확인한 뒤에만 이용권을 켭니다.

## 구조

```
kidrecord/
  app.py    # API (FastAPI + SQLite)
  media.py  # 사진 정리, 서명 URL
  poem.py   # 동시 생성 인터페이스와 가짜 생성기
tests/test_app.py
```
