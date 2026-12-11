"""Google Antigravity 모델 한도 — 실행 중인 Antigravity의 로컬 language server에 직접 묻는다.

Antigravity(2.39 기준)는 켜질 때 language_server.exe를 띄우고 ~/.gemini/antigravity/daemon/hub_<포트>.json에
{"pid", "httpsPort", "httpPort", "lsVersion", "csrfToken"}를 남긴다. 그 httpPort(127.0.0.1)로
POST /exa.language_server_pb.LanguageServerService/GetUserStatus를 X-Codeium-Csrf-Token 헤더와 함께 보내면
userStatus.cascadeModelConfigData.clientModelConfigs[].quotaInfo{remainingFraction, resetTime}가 온다.
같은 한도를 나눠 쓰는 모델(예: Gemini 4 Hydrogen Low~XHigh)은 값이 같으므로 한 줄로 묶는다.

비공식 인터페이스라 예고 없이 바뀔 수 있다. 토큰은 127.0.0.1로만 보내고 저장하지 않는다.
Antigravity가 꺼져 있으면 data/antigravity.json에 남긴 마지막 값을 "N분 전"으로 보여 준다.
꺼진 프로세스의 hub 파일도 남아 있으므로 최근 파일부터 차례로 시도한다.
"""
import glob
import json
import os
import time
import urllib.error
import urllib.request

from . import bridge
from .base import Provider, ProviderError, Row, fmt_until, parse_iso

DAEMON_DIR = os.path.join(os.path.expanduser("~"), ".gemini", "antigravity", "daemon")
CACHE_PATH = os.path.join(bridge.DATA_DIR, "antigravity.json")
URL = "http://127.0.0.1:{port}/exa.language_server_pb.LanguageServerService/GetUserStatus"
BODY = b'{"metadata":{"ideName":"antigravity","extensionName":"antigravity","locale":"en"}}'


def query_status(timeout=5):
    """hub 파일을 최근 것부터 시도해 GetUserStatus 응답(dict)을 돌려준다. 실행 중인 것이 없으면 None."""
    files = sorted(glob.glob(os.path.join(DAEMON_DIR, "hub_*.json")), key=os.path.getmtime, reverse=True)
    for path in files[:5]:
        try:
            with open(path, encoding="utf-8-sig") as f:
                hub = json.load(f)
            port, token = int(hub["httpPort"]), str(hub["csrfToken"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        req = urllib.request.Request(URL.format(port=port), data=BODY, method="POST", headers={
            "Content-Type": "application/json", "Connect-Protocol-Version": "1", "X-Codeium-Csrf-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise ProviderError(f"Antigravity가 요청을 거부함 (HTTP {e.code})", e.code) from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue  # 꺼진 프로세스가 남긴 파일
    return None


def group_name(model_id, label, groups):
    for key, g in groups.items():
        if model_id.startswith(key) and isinstance(g, dict) and g.get("displayName"):
            return g["displayName"]
    return label.split(" (")[0]


def parse_status(status):
    """[(이름, 사용 %, 리셋 ISO 문자열)]. 같은 한도(남은 비율·리셋 시각)를 쓰는 모델은 묶는다."""
    data = ((status or {}).get("userStatus") or {}).get("cascadeModelConfigData")
    if not isinstance(data, dict) or not isinstance(data.get("clientModelConfigs"), list):
        raise ProviderError("Antigravity 응답 형식이 바뀐 듯함")
    groups = data.get("groupedModels") if isinstance(data.get("groupedModels"), dict) else {}
    pools = {}
    for c in data["clientModelConfigs"]:
        q = c.get("quotaInfo") if isinstance(c, dict) else None
        if not q or c.get("disabled"):
            continue
        frac = q.get("remainingFraction", 0.0)  # 다 쓰면 필드가 빠질 수 있다(protobuf 기본값)
        if not isinstance(frac, (int, float)):
            continue
        name = group_name(str(c.get("modelId") or ""), str(c.get("label") or "모델"), groups)
        key = (round(frac, 6), q.get("resetTime"))
        names = pools.setdefault(key, [])
        if name not in names:
            names.append(name)
    rows = []
    for (frac, reset), names in pools.items():
        label = names[0] + (f" 외 {len(names) - 1}" if len(names) > 1 else "")
        rows.append((label, max(0.0, min(100.0, (1 - frac) * 100)), reset))
    return rows


def tier_name(status):
    plan = (((status or {}).get("userStatus") or {}).get("planStatus") or {}).get("planInfo") or {}
    tier = str(plan.get("teamsTier") or "").replace("TEAMS_TIER_", "").replace("_", " ").title()
    return tier


class Antigravity(Provider):
    type = "antigravity"
    title = "Google Antigravity"
    short = "AG"
    interval = 60

    def __init__(self, options):
        super().__init__(options)
        self._cache = None
        try:
            with open(CACHE_PATH, encoding="utf-8-sig") as f:
                c = json.load(f)
            if isinstance(c, dict) and isinstance(c.get("pools"), list):
                self._cache = c
        except (OSError, ValueError):
            pass

    def _save_cache(self):
        tmp = CACHE_PATH + ".tmp"
        try:
            os.makedirs(bridge.DATA_DIR, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, ensure_ascii=False)
            os.replace(tmp, CACHE_PATH)
        except OSError:
            pass

    def fetch(self):
        status = query_status()
        if status is not None:
            pools = parse_status(status)
            if not pools:
                raise ProviderError("Antigravity에 한도가 있는 모델이 없음 (로그인 확인)")
            self._cache = {"ts": time.time(), "tier": tier_name(status), "pools": pools}
            self._save_cache()
        elif self._cache is None:
            raise ProviderError("Antigravity가 실행 중이 아님 — 켜면 1분 안에 표시됩니다")

        c = self._cache
        self.updated_at = c["ts"]
        self.title = f"Google Antigravity {c['tier']}".strip()
        now = time.time()
        rows = []
        for label, pct, reset in c["pools"]:
            reset_dt = parse_iso(reset)
            if status is None and reset_dt and reset_dt.timestamp() <= now:
                rows.append(Row(label, "0%", 0.0, "리셋됨"))  # 꺼진 동안 리셋 시각이 지났으면 한도가 다시 찬 것
            else:
                rows.append(Row(label, f"{pct:.0f}%", pct, fmt_until(reset_dt)))
        if status is None:
            rows.append(Row("", note=f"Antigravity가 꺼져 있음 — {int((now - c['ts']) // 60)}분 전 값"))
        return rows
