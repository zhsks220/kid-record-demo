"""AI 동시 생성은 서버에서만 호출한다.

실제 서비스에서는 외부 AI API를 붙이고 키는 서버 환경변수에만 둔다. 화면 코드에는 키도 프롬프트도 내려가지 않는다.
데모는 네트워크 없이 돌도록 규칙 기반 가짜 생성기를 쓴다.
"""
from __future__ import annotations

from typing import Protocol


class PoemGenerator(Protocol):
    def generate(self, *, child_nickname: str, months: int, memo: str, child_said: str, special: bool) -> str: ...


class FakeGenerator:
    def generate(self, *, child_nickname: str, months: int, memo: str, child_said: str, special: bool) -> str:
        if months < 24:
            lines = [f"{child_nickname}야", memo.strip(), "엄마 아빠가 웃어요"]
        else:
            lines = [f"{child_nickname}가 말했지", f"\"{child_said.strip()}\"" if child_said else memo.strip(), "오늘도 반짝 자랐네"]
        if special:
            lines.insert(0, "[특별한 날의 짧은 동화]")
        return "\n".join(lines)


def months_between(born_ym: str, today_ym: str) -> int:
    by, bm = map(int, born_ym.split("-"))
    ty, tm = map(int, today_ym.split("-"))
    return (ty - by) * 12 + (tm - bm)
