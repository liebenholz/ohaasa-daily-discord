import os
import json
import urllib.request
from http.server import BaseHTTPRequestHandler
from nacl.signing import VerifyKey
from nacl.exceptions import BadSignatureError

from channels import get_channel, set_channel, remove_channel
from notifier import send_test_message, notify_channel_event

# ─────────────────────────────────────────────
# 환경변수 (lazy — import 시점에 읽지 않음)
# ─────────────────────────────────────────────
def _get_public_key():
    return os.environ["DISCORD_PUBLIC_KEY"]

GH_USER   = os.environ.get("GH_USER", "liebenholz")
GH_REPO   = os.environ.get("GH_REPO", "ohaasa-daily-discord")
GH_BRANCH = os.environ.get("GH_BRANCH", "main")

LATEST_URL = (
    f"https://raw.githubusercontent.com/{GH_USER}/{GH_REPO}/{GH_BRANCH}/data/latest.json"
)

TYPE_PONG            = 1
TYPE_CHANNEL_MESSAGE = 4
FLAG_EPHEMERAL       = 64

PERMISSION_MANAGE_GUILD = 0x20

RATING_LABELS = {
    "money":  "💰 금전",
    "love":   "💕 애정",
    "work":   "💼 업무",
    "health": "🍎 건강",
}


# ─────────────────────────────────────────────
# 서명 검증
# ─────────────────────────────────────────────
def verify_signature(signature_hex, timestamp, body):
    try:
        VerifyKey(bytes.fromhex(_get_public_key())).verify(
            f"{timestamp}{body}".encode(), bytes.fromhex(signature_hex)
        )
        return True
    except (BadSignatureError, ValueError):
        return False


# ─────────────────────────────────────────────
# 데이터 조회
# ─────────────────────────────────────────────
def fetch_latest():
    req = urllib.request.Request(LATEST_URL, headers={"Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


# ─────────────────────────────────────────────
# 임베드 생성 (한국어 전용, 컴팩트)
# ─────────────────────────────────────────────
def build_embed(sign_kr, data):
    mode = data.get("mode", "weekday")
    sign = (data.get("signs") or {}).get(sign_kr)

    if not sign:
        return {
            "title": f"❌ {sign_kr} 운세를 찾지 못했습니다",
            "description": "아직 오늘 데이터가 갱신되지 않았거나, 사이트 구조가 변경되었을 수 있습니다.",
            "color": 0xE74C3C,
        }

    rank = sign.get("rank", 0)
    emoji = {1: "🥇", 2: "🥈", 3: "🥉"}.get(rank, "🔹")

    content_ko = sign.get("content_ko") or "(번역 데이터가 준비되지 않았습니다)"

    if mode == "mezamashi":
        # 예비 사이트(めざましテレビ) — 방송 화면과 같은 형식:
        # 순위·별자리 / 본문 / 🍀 색 / 포인트(1·12위는 럭키 퍼슨) / 🍀 럭키 메뉴(12위)
        lines = [f"{emoji} **{rank}위 {sign_kr}**", "", content_ko]
        lucky = " / ".join(v for v in (sign.get("lucky_color_ko"), sign.get("lucky_item_ko")) if v)
        if lucky or sign.get("lucky_menu_ko"):
            lines.append("")
            if lucky:
                lines.append(f"🍀 {lucky}")
            if sign.get("lucky_menu_ko"):
                lines.append(f"🍀 {sign['lucky_menu_ko']}")
        return {
            "title": f"✨ 오늘의 {sign_kr} 운세 ✨",
            "description": "\n".join(lines),
            "color": 0x9B59B6,
            "footer": {"text": f"{data.get('date', '')} · 예비(메자마시) 기준"},
        }

    lines = [content_ko]

    lucky_color_ko = sign.get("lucky_color_ko")
    lucky_item_ko  = sign.get("lucky_item_ko")
    if lucky_color_ko or lucky_item_ko:
        lines.append("")
        if lucky_color_ko:
            lines.append(f"🎨 {lucky_color_ko}")
        if lucky_item_ko:
            lines.append(f"🍀 {lucky_item_ko}")

    lines.append("")
    lines.append(f"순위: {emoji} {rank}위")

    ratings = sign.get("ratings") or {}
    for key, label in RATING_LABELS.items():
        if key in ratings:
            count = ratings[key]
            stars = "⭐" * count if count > 0 else "—"
            lines.append(f"{label}: {stars}")

    return {
        "title": f"✨ 오늘의 {sign_kr} 운세 ✨",
        "description": "\n".join(lines),
        "color": 0x9B59B6,
        "footer": {
            "text": f"{data.get('date', '')} · {'평일' if mode == 'weekday' else '주말'} 기준"
        },
    }


def ephemeral(content):
    return {
        "type": TYPE_CHANNEL_MESSAGE,
        "data": {"content": content, "flags": FLAG_EPHEMERAL},
    }


def has_manage_guild(member: dict) -> bool:
    try:
        return (int(member.get("permissions", "0")) & PERMISSION_MANAGE_GUILD) != 0
    except (TypeError, ValueError):
        return False


# ─────────────────────────────────────────────
# 알림 채널 설정 커맨드 (/오하아사설정)
# ─────────────────────────────────────────────
def handle_settings_command(interaction):
    guild_id = interaction.get("guild_id")
    if not guild_id:
        return ephemeral("이 명령어는 서버 안에서만 사용할 수 있습니다.")

    member = interaction.get("member") or {}
    if not has_manage_guild(member):
        return ephemeral("이 명령어는 '서버 관리' 권한이 있는 사용자만 사용할 수 있습니다.")

    sub = ((interaction.get("data") or {}).get("options") or [{}])[0]
    sub_name = sub.get("name")

    if sub_name == "알림설정":
        sub_opts = {o["name"]: o["value"] for o in sub.get("options", [])}
        channel_id = sub_opts.get("채널")
        if not channel_id:
            return ephemeral("채널을 지정해주세요.")

        previous_channel_id = get_channel(guild_id)
        set_channel(guild_id, channel_id)

        test = send_test_message(channel_id)

        user = (member.get("user") or {})
        actor = user.get("username") or user.get("id") or "알 수 없음"
        if previous_channel_id is None:
            notify_channel_event("register", guild_id, channel_id, actor, test_result=test)
        elif previous_channel_id != channel_id:
            notify_channel_event(
                "change", guild_id, channel_id, actor,
                previous_channel_id=previous_channel_id, test_result=test,
            )
        # previous_channel_id == channel_id (동일 채널 재등록)는 실질적 변경이 아니므로 알림 생략

        if test["outcome"] == "success":
            return ephemeral(
                f"✅ 알림 채널이 <#{channel_id}>(으)로 설정되었습니다. 테스트 메시지 전송 확인.\n"
                f"-# 서버 ID: {guild_id}"
            )
        if test["outcome"] == "permanent" and test.get("status_code") in (403, 404):
            return ephemeral(
                f"⚠️ 채널은 등록되었지만 테스트 메시지 전송에 실패했습니다.\n "
                f"봇에게 <#{channel_id}> 채널의 '채널 보기'/'메시지 보내기' 권한이 없는 것으로 보입니다.\n"
                f"채널 권한에서 봇 역할에 권한을 허용해주시면, 다시 등록하지 않아도 다음 발송부터 자동으로 반영됩니다.\n"
                f"-# 서버 ID: {guild_id}"
            )
        return ephemeral(
            f"✅ 알림 채널이 <#{channel_id}>(으)로 설정되었습니다. \n"
            f"테스트 메세지 전송은 다음 오류로 실패했습니다: {test.get('message') or test['outcome']}\n"
            f"-# 서버 ID: {guild_id}"
        )

    if sub_name == "알림확인":
        channel_id = get_channel(guild_id)
        if not channel_id:
            return ephemeral(f"아직 알림 채널이 설정되지 않았습니다.\n-# 서버 ID: {guild_id}")
        return ephemeral(f"현재 알림 채널: <#{channel_id}>\n-# 서버 ID: {guild_id}")

    if sub_name == "알림해제":
        channel_id = get_channel(guild_id)
        if not channel_id:
            return ephemeral("설정된 알림 채널이 없습니다.")
        remove_channel(guild_id)

        user = (member.get("user") or {})
        actor = user.get("username") or user.get("id") or "알 수 없음"
        notify_channel_event("remove", guild_id, channel_id, actor)

        return ephemeral("✅ 알림 채널 설정이 해제되었습니다.")

    return ephemeral("지원하지 않는 하위 명령입니다.")


# ─────────────────────────────────────────────
# 인터랙션 처리
# ─────────────────────────────────────────────
def handle_interaction(interaction):
    if interaction.get("type") == 1:
        return {"type": TYPE_PONG}

    if interaction.get("type") == 2:
        data = interaction.get("data", {})
        name = data.get("name")

        if name == "오하아사":
            opts = {o["name"]: o["value"] for o in data.get("options", [])}
            sign_kr = opts.get("별자리")
            try:
                horoscope = fetch_latest()
                return {
                    "type": TYPE_CHANNEL_MESSAGE,
                    "data": {"embeds": [build_embed(sign_kr, horoscope)]},
                }
            except Exception as e:
                return {
                    "type": TYPE_CHANNEL_MESSAGE,
                    "data": {"content": f"❌ 운세 조회 실패: {e}", "flags": FLAG_EPHEMERAL},
                }

        if name == "오하아사설정":
            try:
                return handle_settings_command(interaction)
            except Exception as e:
                return ephemeral(f"❌ 설정 처리 실패: {e}")

    return {
        "type": TYPE_CHANNEL_MESSAGE,
        "data": {"content": "지원하지 않는 명령입니다.", "flags": FLAG_EPHEMERAL},
    }


# ─────────────────────────────────────────────
# Vercel 엔트리포인트 — 반드시 소문자 'handler'
# ─────────────────────────────────────────────
class handler(BaseHTTPRequestHandler):
    # ⚠️ 이 배포에서는 /api/* 요청이 전부 이 파일로 들어온다 (api/health.py 같은 별도 파일은
    # 자기 경로로 연결되지 않음). 그래서 Discord 외 엔드포인트는 여기서 경로로 분기한다.
    # 새 모듈은 분기 안에서만 import해서, 문제가 생겨도 Discord 응답에 영향이 없게 한다.
    def _route(self) -> str:
        return self.path.split("?")[0].rstrip("/")

    def _send(self, status: int, content_type: str, body: bytes):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)

        # QStash가 15분마다 호출하는 기준 사이트 점검 (Discord 서명이 아니라 QStash 서명으로 검증)
        if self._route() == "/api/health":
            try:
                from health_entry import handle_health_request
                status, payload = handle_health_request(self.headers.get("Upstash-Signature", ""), raw)
            except Exception as e:
                print(f"❌ /api/health 처리 실패: {e}")
                status, payload = 500, {"error": str(e)}
            self._send(status, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            return

        body = raw.decode("utf-8")

        signature = self.headers.get("X-Signature-Ed25519", "")
        timestamp = self.headers.get("X-Signature-Timestamp", "")

        if not verify_signature(signature, timestamp, body):
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"invalid request signature")
            return

        response = handle_interaction(json.loads(body))
        body_bytes = json.dumps(response, ensure_ascii=False).encode("utf-8")

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body_bytes)))
        self.end_headers()
        self.wfile.write(body_bytes)

    def do_GET(self):
        route = self._route()

        # 주말 기준 사이트 도쿄 중계 (RELAY_TOKEN 헤더 필요) — source_relay.py 참고
        if route == "/api/relay":
            try:
                from source_relay import handle_relay_request
                status, content_type, body = handle_relay_request(self.headers.get("X-Relay-Token", ""))
            except Exception as e:
                print(f"❌ /api/relay 처리 실패: {e}")
                status, content_type, body = 500, "application/json; charset=utf-8", json.dumps({"error": str(e)}).encode("utf-8")
            self._send(status, content_type, body)
            return

        # 브라우저 확인용
        if route == "/api/health":
            msg = b"ohaasa health endpoint: OK (signed POST only)"
        else:
            msg = b"ohaasa interactions endpoint: OK (POST only)"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(msg)))
        self.end_headers()
        self.wfile.write(msg)
