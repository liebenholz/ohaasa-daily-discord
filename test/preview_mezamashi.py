"""예비 사이트(めざましテレビ) 미리보기 — 테스트 웹후크로만 전송

main.py가 예비 사이트로 대체됐을 때 나갈 메시지를 등록 서버에 보내기 전에 확인한다.
  1) 서버 채널에 나갈 '순위 목록' 임베드 (전날 대비 ▲▼ 포함)
  2) /운세 명령으로 보게 될 별자리별 임베드 12개 (1위 → 12위, 일본어 원문 대조)

데이터 저장·커밋·등록 서버 발송은 하지 않는다. 오늘자가 아니어도 지금 올라와 있는 날짜로 보여준다.

필요한 환경변수:
  TEST_DISCORD_WEBHOOK: 테스트 채널의 웹후크 URL
  DEEPL_API_KEY:        번역 (없으면 일본어 원문 그대로)
"""

import os
import sys
import json
import time
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main
from api.index import build_embed

TEST_WEBHOOK = os.environ.get("TEST_DISCORD_WEBHOOK")
SEND_DELAY = 0.6   # 웹후크 rate limit 대비 (초)
USERNAME = "🧪 오하아사 프리뷰 (예비 사이트)"


def post(embed: dict) -> bool:
    r = requests.post(TEST_WEBHOOK, json={"username": USERNAME, "embeds": [embed]}, timeout=10)
    if r.status_code not in (200, 204):
        print(f"  ⚠️  전송 실패: {r.status_code} {r.text[:200]}")
        return False
    return True


def load_mezamashi() -> dict:
    """예비 사이트를 한 번 읽어 번역까지 마친 latest.json 형태로 돌려준다 (저장하지 않음)."""
    url = main.SIGN_CONFIG["mezamashi"]["json_url"]
    r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0 (compatible; ohaasa-daily-discord)",
                                               "Cache-Control": "no-cache"})
    r.raise_for_status()
    text = r.content.decode("utf-8-sig")
    page_iso = main._mezamashi_date_iso(json.loads(text)) or "?"
    today_iso = main.get_date_iso()
    note = "오늘자" if page_iso == today_iso else f"⚠️ 오늘({today_iso})자가 아님"
    print(f"📂 예비 사이트 데이터: {page_iso} ({note})")

    detail = main.parse_mezamashi(text)
    if not main._is_full_ranking(detail):
        print(f"⚠️  순위 12개를 온전히 읽지 못함 ({len(detail)}개) — 실제 발송에서는 이 경우 사용하지 않습니다")
    detail = main.enrich_with_translation(detail, "mezamashi", main.build_translator())
    return {"date": page_iso, "mode": "mezamashi", "source_url": main.SIGN_CONFIG["mezamashi"]["url"],
            "signs": detail, "_note": note}


def ranking_embed(data: dict) -> dict:
    """main.send_discord가 서버 채널에 보내는 임베드와 같은 모양"""
    prev_ranks = main.load_previous_ranks(data["date"])
    return {
        "title": f"🧪 [PREVIEW] ✨ **오늘의 오하아사 별자리 순위** ✨\n",
        "description": main.format_ranking_message(data["signs"], prev_ranks),
        "color": 0x9B59B6,
        "url": "https://x.com/Hi_Ohaasa",
        "footer": {"text": f"{data['date']} · {main.MODE_LABEL['mezamashi']} 기준 · {data['_note']}"},
    }


def sign_embed(sign_kr: str, data: dict, index: int, total: int) -> dict:
    embed = build_embed(sign_kr, data)
    embed["title"] = f"🧪 [PREVIEW] {embed.get('title', '')}"
    sign = data["signs"][sign_kr]
    lines = [f"[{index}/{total}] {embed.get('footer', {}).get('text', '')}", f"🇯🇵 {sign.get('content_ja', '')}"]
    extras = [f"{label}: {sign[key]}" for key, label in (
        ("lucky_color_ja", "색"), ("lucky_person_ja", "퍼슨"), ("lucky_point_ja", "포인트"),
        ("lucky_menu_ja", "메뉴"), ("advice_ja", "어드바이스")) if sign.get(key)]
    if extras:
        lines.append(" | ".join(extras))
    embed["footer"] = {"text": "\n".join(lines)[:2000]}
    return embed


def run():
    if not TEST_WEBHOOK:
        print("❌ 환경변수 TEST_DISCORD_WEBHOOK 이 설정되지 않았습니다.")
        sys.exit(1)

    data = load_mezamashi()
    signs = sorted(data["signs"], key=lambda s: data["signs"][s]["rank"])
    total = len(signs)

    print(f"\n📤 순위 목록 + 별자리 {total}개를 테스트 웹후크로 전송합니다...\n")
    ok = post(ranking_embed(data))
    print(f"  {'✅' if ok else '⚠️'} 순위 목록")
    success = int(ok)
    for i, sign_kr in enumerate(signs, start=1):
        time.sleep(SEND_DELAY)
        if post(sign_embed(sign_kr, data, i, total)):
            success += 1
            print(f"  ✅ [{i}/{total}] {sign_kr}")

    print(f"\n✨ 완료: {success}/{total + 1} 성공")
    if success < total + 1:
        sys.exit(1)


if __name__ == "__main__":
    run()
