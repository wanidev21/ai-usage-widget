# AI 사용량 위젯 — 개발 가이드

Windows 전용 데스크톱 위젯. AI 툴 사용량(Claude 플랜 한도·Claude Code 로그, Grok·Gemini·ChatGPT 웹앱, Anthropic/OpenAI/xAI API 비용)을 화면 구석의 작은 창이나 작업 표시줄 위 두 줄 요약으로 보여 준다.

- **의존성 없음**: Python 표준 라이브러리(tkinter, ctypes, urllib, winreg)만 쓴다. pip 패키지를 추가하지 않는다.
- **언어**: UI 문자열, 주석, 오류 메시지, 문서는 모두 한국어로 쓴다.
- **사용자 문서**는 `README.md`(한국어)다. 기능이나 동작을 바꾸면 README도 같은 커밋에서 고친다.

---

## 1. 실행과 확인

| 항목 | 내용 |
|---|---|
| 요구 사항 | Windows 10/11, Python 3.10+ (python.org 설치본, tkinter 포함) |
| 실행 | `pythonw ai_usage_widget.pyw` 또는 더블클릭. 콘솔이 없으므로 오류는 `widget.log`에서 본다(1MB를 넘으면 `widget.log.1`로 넘김) |
| 중복 실행 | 뮤텍스 `AIUsageWidget_SingleInstance`. 이미 떠 있으면 새 인스턴스는 **조용히 종료**한다 |
| 다시 켜기 | 실행할 때마다 시작 메뉴 바로가기 `AI 사용량 위젯.lnk`가 없으면 만든다(`ensure_start_menu_shortcut`). 사용자는 Windows 키 → "AI 사용량"으로 다시 켠다 |
| 코드 수정 후 | 기존 위젯을 먼저 끈다(우클릭 → 종료, 또는 아래 명령). 그러지 않으면 옛 코드가 계속 돈다 |
| 설정 변경 후 | 우클릭 → "설정 다시 불러오기"(`Widget.load()`가 워커·섹션·플러그인을 다시 만든다). bridge 포트는 바뀌지 않으니 포트를 바꾸면 재실행 |
| 빌드·테스트 | 빌드 단계도 자동 테스트도 없다. 아래 "3. 검증 방법"대로 직접 띄워서 확인한다 |

떠 있는 위젯을 끄는 명령(PowerShell):

```powershell
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
  Where-Object { $_.CommandLine -like '*ai_usage_widget*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

`config.json`이 없으면 처음 실행할 때 `DEFAULT_CONFIG`로 만든다. `DEFAULT_CONFIG`(`ai_usage_widget.pyw`)와 `config.example.json`은 **내용이 같아야 한다**(확인됨). 하나를 바꾸면 다른 것도 바꾼다.

---

## 2. 구조

```
ai_usage_widget.pyw   메인. Widget(창·메뉴·드래그·최소화·투명도·작업표시줄 모드), Section(섹션 UI),
                      SummaryView(최소화 요약 그리기), DockMirror(다른 모니터 작업표시줄의 요약 복제 창),
                      dock_geometry(작업표시줄 모드 위치 계산, 부수 효과 없음), Worker(프로바이더별 스레드)
fullscreen.py         Win32 ctypes 전부: 모니터 목록(monitors)/작업 영역, 작업표시줄 위치(taskbar), 화면 픽셀(grab_row),
                      z 순서(below_taskbar), 전체화면 감지(FullscreenWatcher), 포커스 없이 숨기기/보이기
alerts.py             AlertTracker(임계값마다 한 번만 알림, 10%p 넘게 내려가야 리셋), show_toast(PowerShell 알림)
providers/
  __init__.py         discover(): providers/·plugins/의 Provider 하위 클래스(type 있는 것)를 자동으로 REGISTRY에 등록
  base.py             Row, ProviderError, Provider, http_json, fmt_until/fmt_usd/fmt_tokens/parse_iso
  claude.py           type "claude": ClaudePlan + ClaudeCode 묶음. data/claude_plan.json 캐시(429 대기 시각 포함)
  claude_plan.py      ~/.claude/.credentials.json OAuth 토큰으로 /api/oauth/usage 조회(비공식). 만료 시 직접 갱신
  claude_code.py      ~/.claude/projects/**/*.jsonl 증분 집계(파일별 바이트 오프셋 캐시)
  pricing.py          모델별 단가 PRICES(입력, 출력, 캐시 읽기 $/MTok), cost_of()
  bridge.py           127.0.0.1:47321 수신 서버. POST /grok, /push/<id> → data/<이름>.json
  grok_web.py         type "grok_web": 확장이 보낸 gRPC-web/protobuf 원본을 직접 해석(decode_credits)
  chatgpt_web.py      type "chatgpt_web": /backend-api/wham/usage 응답에서 used_percent 창을 찾아 표시
  web_usage.py        type "gemini_web": 사용량 화면 글자를 parse_limits()로 해석
  push.py             type "push": 외부가 보낸 rows를 그대로 표시
  antigravity.py      type "antigravity": ~/.gemini/antigravity/daemon/hub_*.json의 포트·CSRF 토큰으로 로컬 language server
                      GetUserStatus 조회(127.0.0.1만). 같은 한도 모델은 묶음. 꺼져 있으면 data/antigravity.json 캐시
  anthropic_api.py / openai_api.py / xai_api.py   Admin/Management 키로 API 비용 조회
plugins/_example.py   새 프로바이더 템플릿(`_`로 시작하므로 로드되지 않음)
grok_extension/       크롬 MV3 확장(background.js, usage_page.js, manifest.json)
```

### 2.1 데이터 흐름

1. `Widget.load()`가 `config.json`의 `providers` 중 `enabled`인 dict 항목마다 `REGISTRY[type](opts)`를 만들고 `Worker` 스레드를 띄운다. 간격은 `max(30, interval)`초.
2. `Worker`는 매 주기 `wake`를 **먼저 지우고** `provider.fetch()`를 부른 뒤 `(idx, title, rows, err, ts)`를 큐에 넣는다. 조회 중에 bridge가 깨우면 신호가 남아 바로 한 번 더 돈다.
3. 메인 스레드의 `_poll()`(500ms)이 큐를 비우며 `Section.update()`, 최소화 요약, 알림 검사를 한다. 항목별로 예외를 잡고, 다음 예약은 `finally`에서 한다(예외 하나로 갱신이 영영 멈추던 문제 방지).
4. `load()`를 다시 부르면 새 큐를 만든다. 옛 워커는 자기 옛 큐 참조에만 넣으므로 엉뚱한 섹션에 섞이지 않는다.
5. 섹션 키는 `"{type}:{providers 목록 전체 안 순번}"`이다(꺼진 항목도 센다). 접힘 상태(`collapsed`)와 알림 상태(`alerted`)가 이 키로 `state.json`에 저장된다. 켜고 꺼도 키는 그대로지만, `config.json`에서 **항목 순서를 바꾸거나 중간에 끼워 넣으면** 기록이 다른 섹션에 붙을 수 있다(알려진 한계).
6. 우클릭 → "표시할 AI"(`_provider_menu`)는 `providers` 항목마다 체크 메뉴를 만들고, 고르면 `config.json`의 `enabled`만 바꿔 저장한 뒤 `load()`한다. config가 깨졌으면 기본값으로 덮어쓰지 않고 아무것도 바꾸지 않는다(키 보호). 꺼진 프로바이더는 워커를 만들지 않으므로 조회도 하지 않는다.

### 2.2 bridge(브라우저 확장 → 위젯)

- 확장이 3분마다 grok.com 내부 RPC와 chatgpt.com `/backend-api/wham/usage`를 본인 로그인 상태로 호출해 `POST /grok`, `POST /push/chatgpt_web`으로 보낸다. Gemini는 사용자가 연 `gemini.google.com/usage` 페이지의 % 주변 글자만 `usage_page.js`가 보낸다(창을 따로 열지 않는다. 사용자가 불편해해서 뺐다).
- 수신하면 `bridge.on_receive(name)`가 `bridge_name`이 같은 워커를 바로 깨운다.
- 포트를 못 잡으면 오류 문자열을 돌려주고 `RETRY_SECS`(60초)마다 다시 시도한다. 한 번 뜬 서버는 프로세스가 끝날 때까지 유지된다.

### 2.3 창 모드와 표시 상태

본 창은 `overrideredirect` + `-topmost`인 tk 창 하나이고, 작업표시줄 모드에서는 다른 모니터마다 복제 창(`DockMirror`, Toplevel)이 붙는다. 모드는 세 가지다.

| 모드 | 상태 키 | 위치 결정 | 비고 |
|---|---|---|---|
| 일반(펼침) | `x`, `y` | `_place()` → `_keep_on_screen()` | 30초마다(`_tick`)와 드래그가 끝날 때 화면 안으로 당긴다 |
| 일반(최소화) | `mini` | 같음 | 한 줄 요약 |
| 작업표시줄 (기본) | `dock`(없으면 True), `dock_right`, `dock_y` | `_place_docked()` | 접히면 작업표시줄 **안**, 펼치면 작업표시줄 **바로 위**. dock 좌표가 없으면 일반 모드 저장 위치(`x`, `y`)의 모니터에 붙는다 |

**작업표시줄 모드 규칙** (`_place_docked`, `_watch_dock`):

- 값 길이가 변해도 자리가 밀리지 않게 **오른쪽 끝(`dock_right`)**을 저장하고, 모니터는 `dock_y`로 고른다. `x`, `y`(일반 모드 위치)는 건드리지 않는다.
- 위치 계산은 `dock_geometry(right, point, w, h, mini)` 한 곳에서 한다(본 창·복제 창 공용, 부수 효과 없음). `work`와 `mon`의 차이가 아니라 **실제 작업표시줄 창의 사각형**(`fullscreen.taskbar`)으로 정한다. 탐색기가 재시작되면 핸들이 바뀌므로 매번 새로 찾는다. `taskbar()`는 `(있는지, 보이는 사각형)`을 돌려준다 — `(True, None)`은 자동 숨김으로 내려감, `(False, None)`은 그 모니터에 작업표시줄 없음.
- **자동 숨김 작업표시줄**: 작업 영역이 모니터 전체와 같으면 자동 숨김으로 본다(`bar_auto_hide`). 작업표시줄이 내려가 있으면(모니터와 겹친 두께 ≤ 8px) 접힌 위젯도 `bar_hidden`으로 숨긴다. 이때 감시 간격을 250ms로 줄여 작업표시줄이 올라오면 바로 같이 보인다. 위젯 위에 마우스를 올려도 작업표시줄은 내려가지 않는다(실측).
- **z 순서**: 작업표시줄을 누르면 작업표시줄이 위젯 위로 올라온다. `below_taskbar()`로 그 경우에만 `keep_topmost`를 부른다. **무조건 1초마다 올리지 않는다** — 다른 앱의 메뉴·툴팁 같은 맨 위 창을 가린다.
- **펼친 창 접기**: 펼친 뒤 위젯의 창(본 창 또는 복제 창)이 포커스를 받았다가 다른 창(작업표시줄 포함)으로 포커스가 가면 바로 접고, 아니면 마우스가 `DOCK_COLLAPSE_SECS`(10초) 벗어나 있으면 접는다. 우클릭 메뉴가 떠 있는 동안(`menu_open`)은 접지 않는다.
- **✕ 없음**: 작업표시줄 모드에서 펼친 창에는 ✕(종료) 버튼을 두지 않는다(`_sync_buttons`). 펼친 창을 닫으려다 위젯을 통째로 꺼 버리는 실수가 있었다. 접기는 —, 종료는 우클릭 메뉴.
- **색 (글자만 보이게)**: 접힌 요약은 작업표시줄의 **실제 픽셀 색**을 배경으로 쓴다. `sample_taskbar_rgb`가 `SAMPLE_SECS`(3초)마다 창 좌우 ±80px, 작업표시줄 위아래 가장자리 근처 두 줄(맨 위 1px 테두리 제외)을 읽어 채널별 중앙값을 낸다(아이콘·옆 위젯 픽셀이 섞여도 흔들리지 않게). `palette_from_rgb`가 검정·흰색 중 대비가 큰 쪽으로 글자색(LIGHT/DARK 계열)을 고른다. AI 이름은 `"label"` 토큰(글자색 80%), 오래된 값은 `"muted"`(55%)로 글자색과 배경을 섞는다. 숫자(%) 색은 `VIVID_ON_LIGHT`/`VIVID_ON_DARK`에서 시작해 `readable()`이 배경 대비 `MIN_CONTRAST`(3.5) 이상이 될 때까지 검정/흰색 쪽으로 옮긴다(모든 배경색 격자에서 3.5 이상 확인). 이때 테두리 0, 불투명(alpha 1.0) — 반투명이면 글자까지 흐려진다. 색을 아직 못 읽었으면 Windows 테마(`SystemUsesLightTheme`)의 LIGHT/DARK 배경으로 같은 함수를 쓴다(`fallback_palette`). Win11 작업표시줄은 배경화면에 따라 색이 물들어(실측: 주 모니터 (214,222,236), 보조 (217,217,217)) 고정색으로는 맞지 않는다. 펼친 창은 늘 어둡고 투명도 설정을 따른다.
- **다른 모니터 (`DockMirror`)**: `_sync_mirrors`가 매 틱마다 본 창의 모니터(`_home_monitor_key`)를 뺀 모든 모니터 중 작업표시줄이 있는 곳에 복제 창을 하나씩 둔다(`state["dock_all"]`, 기본 켬). 키는 모니터 사각형 문자열(`fullscreen.rect_key`) — 화면 구성이 바뀌면 키가 바뀌어 위치가 기본값으로 돌아간다. 위치는 `state["mirrors"][키]`(오른쪽 끝). 복제 창도 자동 숨김·전체화면(그 모니터 기준)·z 순서·색 읽기를 각자 한다(`DockMirror.tick`). 복제 창을 누르면 `expand_from`이 본 창을 그 모니터에서 펼친다(`expand_anchor`). 이때 본 창의 저장 위치(`dock_right`, `dock_y`)는 바꾸지 않고, 접으면 원래 모니터로 돌아간다.
- **요약 그리기**: `_summary_parts(docked)`가 색 대신 **색 토큰**(`"muted"`, `"fg"`, `"stale"`, `("pct", n)`)으로 내용을 만들고, 창마다 `SummaryView.render(parts, docked, palette)`가 자기 팔레트로 칠한다. 레이아웃·팔레트가 같으면 바뀐 글자만 고친다(깜빡임 방지).
- 세로 작업표시줄(Win10)처럼 들어갈 자리가 없으면 작업 영역 아래쪽에 붙는다(작업 화면을 조금 가린다 — 알려진 한계).

**표시/숨김은 한 곳에서만** 한다: `fs_hidden`(전체화면) 또는 `bar_hidden`(작업표시줄 내려감)이면 숨김. `_apply_visibility()`만 `fullscreen.hide/show`를 부른다. 새 숨김 사유를 추가할 때도 플래그를 하나 더 두고 이 함수를 거친다.

**전체화면 감지** (`FullscreenWatcher`): 모니터마다 마지막 전체화면 창을 기억한다(`by_monitor`). 포커스가 다른 모니터로 가도 계속 숨기고, 같은 모니터에서 일반 창으로 바꾸면 그 모니터 기록을 지운다(작업표시줄·바탕화면 클릭은 예외). 제목 표시줄이 있는 최대화 창은 전체화면이 아니다(자동 숨김 작업표시줄에서 오판 방지).

**최소화 요약의 신선도**: 마지막 갱신이 실패했거나 `STALE_SUMMARY_SECS`(30분)보다 오래된 값은 회색으로 그린다. 접힌 요약만 보고 옛 값을 최신으로 착각하지 않게 하기 위함이다.

---

## 3. 검증 방법 (자동 테스트가 없으므로 필수)

코드를 고친 뒤 최소한 아래를 확인한다. 화면 확인은 PowerShell `System.Drawing`의 `CopyFromScreen`으로 캡처해서 본다.

1. **구문·등록**: `python -c "import providers; print(sorted(providers.REGISTRY))"`, 고친 파일을 `ast.parse`하고, 가능하면 `python -m pyflakes ai_usage_widget.pyw fullscreen.py`.
2. **실행**: 위젯을 재시작한 뒤 몇 초 기다렸다가 `widget.log`가 없거나 새 traceback이 없는지 본다.
3. **작업표시줄 모드**(바꾼 경우): 접힌 요약이 작업표시줄 안·시계 왼쪽에 상자 없이 글자만 보이는지 → 클릭하면 바로 위로 펼쳐지고 ✕가 없는지 → 작업표시줄 빈 곳을 누르면 접히고 위젯이 계속 보이는지. 보조 모니터 작업표시줄(이 PC: `(-1440,1756)~(0,1804)`)에도 요약이 있는지, 그것을 누르면 그 모니터에서 펼쳐지는지. 음수 좌표도 `CopyFromScreen`·`SetCursorPos`로 그대로 캡처·클릭할 수 있다.
4. **전체화면**: 테스트용 tk 창을 `-fullscreen`으로 띄우고 클릭해 포커스를 준다(백그라운드 프로세스는 포커스를 가져올 수 없어 클릭이 필요하다). 숨었다가 창을 닫으면 다시 나타나야 한다.
5. **자동 숨김**: `SHAppBarMessage(ABM_SETSTATE=10, lParam=1)`로 켜고 **반드시 `finally`에서 원래 값으로 되돌린다**. 작업표시줄이 내려가면 위젯도 숨고, 화면 아래로 마우스를 가져가면 같이 나와야 한다.
6. **알림**: `AlertTracker`는 순수 로직이라 Row 목록으로 바로 시험할 수 있다. `show_toast`는 실제 알림이 뜨니 필요할 때만 쓴다.
7. **Grok 해석**: `decode_credits(base64.b64decode(json.load(open('data/grok.json'))['b64']))`로 실제 수신 데이터를 다시 해석해 본다.

사용자의 화면을 클릭·조작하는 검증은 사용자가 쓰는 중일 수 있으니 짧게 끝내고 커서 위치를 되돌린다.

---

## 4. 프로바이더 작성 규칙

- `Provider`를 상속하고 클래스 속성 `type`(고유), `title`, `short`, `interval`을 정한다. `fetch()`는 `Row` 목록을 반환한다. 등록 코드는 고칠 필요 없다(자동 등록). `claude_plan`, `claude_code`도 `type`이 있어 단독으로 쓸 수 있다(README에는 `claude`만 안내).
- `Row(label, value, percent, note, mini)`
  - `percent`가 있으면 막대를 그리고 알림 대상이 된다.
  - 최소화 요약에는 섹션에서 **첫 번째로 `percent`가 있는 Row**가 쓰인다.
  - `mini=True`면 요약 뒤에 값이 덧붙고, `mini="주간"`처럼 문자열이면 그 이름이 값 앞에 붙는다.
- 사용자에게 보여 줄 오류는 `ProviderError`로 던진다. 그 밖의 예외는 Worker가 `widget.log`에 traceback을 남기고 "오류: ..."로 표시한다.
- HTTP는 `base.http_json`을 쓴다. 401/403/404/429와 네트워크 오류를 한국어 `ProviderError`로 바꾸고 `status`에 상태 코드를 담는다.
- 키는 환경변수를 config보다 먼저 읽는다(`ANTHROPIC_ADMIN_KEY`, `OPENAI_ADMIN_KEY`, `XAI_MANAGEMENT_KEY`, `XAI_TEAM_ID`).
- 데이터가 오래되었으면 `updated_at`(epoch)을 실제 수신 시각으로 둔다. 섹션에 "N분 전"이 나오고, 최소화 요약에서도 30분이 지나면 흐려진다.
- bridge로 받는 프로바이더는 `bridge_name`을 정하고 `__init__`에서 `bridge.ensure_server(port)`를 부른다. `fetch()`에서도 다시 불러 포트 재시도 결과를 반영한다.
- ⟳ 버튼은 `invalidate()` 후 워커를 깨운다. 캐시가 있는 프로바이더만 재정의한다.
- **형식이 바뀐 응답을 0%로 보이게 하지 않는다.** 필수 필드가 없으면 "형식이 바뀐 듯함" 류의 `ProviderError`를 던진다(예: `decode_credits`는 설정 메시지가 없으면 `ValueError`).

---

## 5. 지켜야 할 불변 조건

### 위젯 안정성
- **tkinter는 메인 스레드에서만** 만진다. 워커·bridge 스레드는 큐에 넣거나 `Event.set()`만 한다.
- **위젯이 죽으면 안 된다.** `after()`로 도는 루프(`_poll`, `_tick`, `_watch_dock`, `_watch_fullscreen`), 플러그인 로드, 프로바이더 생성은 넓은 `except`로 감싸고 로그만 남긴다(`# noqa: BLE001`). 루프는 예외가 나도 다음 예약이 빠지지 않게 한다.
- `save_json`은 임시 파일에 쓴 뒤 `os.replace`로 바꿔치기한다(원자적 저장). 실패해도 예외를 올리지 않고 로그만 남긴다. 새 영속 파일도 같은 방식으로 쓴다.
- `load_json`은 메모장 BOM 때문에 `utf-8-sig`로 읽는다. 읽은 값의 최상위 형식(dict)을 확인한다(`load_config`, `state`).

### Win32 / 화면
- Win32 `argtypes`/`restype` 선언은 프로세스 전체에서 공유되므로 **`fullscreen.py` 한 곳에서만** 한다. 새 API를 쓰면 거기에 선언을 추가한다(64비트에서 HWND가 잘리지 않게).
- `SetProcessDpiAwareness(1)`(시스템 DPI 인식)을 켠 상태에서 좌표를 계산한다.
- 듀얼 모니터: 보조 모니터는 음수 좌표일 수 있다(이 PC의 보조 모니터는 세로형, `(-1440,-756)~(0,1804)`). `_place`는 저장 좌표가 어느 모니터에든 있으면 그대로 두고, 넘친 부분만 현재 모니터 안으로 당긴다.
- 숨기기/보이기와 맨 위로 올리기는 `SW_SHOWNOACTIVATE`, `SWP_NOACTIVATE`로 **포커스를 빼앗지 않는다**.

### 외부 서비스
- **Claude 플랜 API(429)**: 조회 간격을 줄이거나 캐시(`data/claude_plan.json`)를 우회하지 않는다. `MIN_REFRESH_SECS=60`, 백오프 5→30분. 백오프 중에는 ⟳로도 앞당기지 않고, 대기 시각(`retry_at`)은 캐시에 저장해 재시작·다시 불러오기에도 이어 간다.
- **Claude 토큰 갱신**: `claude auth status`로는 만료 토큰이 갱신되지 않는다(확인됨). 위젯이 `~/.claude/oauth_refresh.lock`(디렉터리)을 잡고 파일을 다시 읽어 아직 만료일 때만 갱신한다. 2분 넘은 잠금은 비정상 종료로 보고 지운다. 갱신 후 파일 쓰기에 실패하면 새 토큰을 메모리(`_unsaved`)에 두고 다음 조회 때 다시 저장한다(옛 refresh_token은 무효가 될 수 있다).
- **비공식 엔드포인트**: Claude `/api/oauth/usage`, Grok `GetGrokCreditsConfig`(protobuf 필드 번호는 `grok_web.decode_credits`), ChatGPT `wham/usage`, Gemini 화면 문구(`web_usage.parse_limits`), Antigravity language server `GetUserStatus`(2.39부터 CSRF 토큰이 실행 인자에 없고 hub 파일에만 있음)는 예고 없이 바뀔 수 있다. 확장은 원본만 넘기고 해석은 위젯이 한다.

### 보안
- `bridge`는 `127.0.0.1`에만 바인드하고, `X-Usage-Widget: 1` 헤더가 없으면 403을 돌려준다(커스텀 헤더 → CORS 사전 요청 → 응답하지 않으므로 웹페이지가 못 보냄). push id는 `^[a-z0-9_-]{1,40}$`, 본문은 256KB 이하. **이 검사들을 약화하지 않는다.**
- 확장은 grok.com·chatgpt.com 쿠키를 `declarativeNetRequest`로 확장 자신의 요청에만 붙이고 위젯으로 보내지 않는다. ChatGPT accessToken과 신원 키(`email`, `user_id`, `account_id` 등)도 보내지 않는다.
- 알림(`show_toast`)에는 외부 push 데이터가 들어갈 수 있다. 글자를 PowerShell 코드에 끼워 넣지 말고 **base64 데이터로만** 넘긴다(here-string `'@` 탈출 방지 — 실측 확인).
- git에 올리지 않는 파일(.gitignore): `config.json`(키), `state.json`, `data/`, `widget.log*`, `*.tmp`.

### 포트 47321
`bridge.DEFAULT_PORT`, `grok_extension/background.js`의 `WIDGET_BASE`, `config.example.json`·`DEFAULT_CONFIG`의 grok_web `port`, README의 예시에 들어 있다. `manifest.json`의 `host_permissions`는 `http://127.0.0.1/*`라 포트가 없다. 바꿀 때는 이 목록을 모두 맞춘다.

---

## 6. 알려진 한계 (고칠 때 참고)

- 세로 작업표시줄에서는 작업표시줄 모드가 작업 화면 아래쪽을 조금 가린다.
- 작업표시줄 모드는 독립 창을 작업표시줄 위에 얹는 방식이다. 작업표시줄 아이콘이 많아 자리가 겹치면 사용자가 좌우로 끌어 옮겨야 한다(공간 예약 API 없음).
- 배경을 작업표시줄 색으로 칠하는 방식이라, Win11 작업표시줄의 미세한 색 변화(배경화면 그라데이션)가 위젯 폭 안에서 크면 경계가 아주 옅게 보일 수 있다. 투명색(`-transparentcolor`)은 글자 사이 클릭이 작업표시줄로 새어 나가 쓰지 않았다.
- 보조 모니터 작업표시줄에는 알림 영역이 없어 `tray_left`가 None이고, 복제 창 기본 위치는 모니터 오른쪽 끝에서 200px 왼쪽이다.
- 저장 위치가 없을 때(처음 붙일 때) `dock_geometry`는 `fullscreen.taskbar_occupants`로 작업표시줄에 올라간 다른 프로그램 창(PC 모니터 위젯 등. 툴팁·클릭 통과 창 제외)을 찾아 그 왼쪽에 놓는다. 왼쪽에 자리가 없으면 원래 자리를 쓴다. 한 번 정한 자리는 저장되므로, 나중에 생긴 창과는 겹칠 수 있다(사용자가 끌어 옮김). 자동 숨김으로 작업표시줄이 내려간 채 처음 붙이면 이 검사를 건너뛴다.
- 섹션 키를 전체 목록 순번으로 바꾸기 전의 state.json에서, 앞쪽 프로바이더가 꺼져 있던 경우 뒤쪽 섹션의 접힘·알림 기록은 이어지지 않는다(이관 코드 없음).
- 일반 모드는 늘 맨 위(topmost)이고, 일반 모드의 ✕는 그대로 종료다(다시 켜기는 시작 메뉴 바로가기). "항상 위" 끄기나 트레이 아이콘으로 숨기기는 아직 없다.
- 섹션 키가 순번 기반이라 `config.json`에서 프로바이더 순서를 바꾸면 접힘·알림 기록이 밀릴 수 있다.
- `claude_code`의 jsonl 캐시는 파일이 같은 크기 이상으로 통째로 바뀌는 경우를 감지하지 못한다(Claude Code 로그는 덧붙이기만 하므로 실사용 영향 낮음).
- 확장의 `send()`는 위젯이 꺼져 있을 때 보낸 값을 버린다. Grok·ChatGPT는 3분 뒤 다시 오지만, Gemini는 사용량 페이지를 다시 열어야 한다.
- 위젯을 클릭하면 위젯이 포커스를 가져간다(펼친 창을 "다른 곳 클릭 시 접기"에 이 동작을 쓴다).
- 단가(`providers/pricing.py`의 `PRICES`)로 계산한 `show_code_usage` 비용은 실제 청구액이 아니라 추정치다.
