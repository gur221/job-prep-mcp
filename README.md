# 취업준비 도우미 (job-prep-mcp)

내 스펙을 저장해 두고, 지금 올라와 있는 **실제 채용공고**와 비교해 주는 MCP 서버와 웹 채팅입니다.
"나만의 MCP 만들기" 실습으로 만들었고, 내 컴퓨터에서 혼자 쓰는 용도입니다.

![회사별 비교 그래프와 공고 카드](docs/screenshot.png)

<sub>화면 속 스펙은 가짜 인물의 것입니다.</sub>

## 할 수 있는 것

- **스펙 인터뷰**: 전공, 어학, 자격증, 프로젝트 등 15가지를 하나씩 물어보고 저장합니다.
- **회사 추천**: 공공기관과 민간기업의 실제 공고에서 내 스펙과 희망 직무에 맞는 곳을 골라 줍니다.
- **공고 카드와 비교 그래프**: 필수 요건과 우대 사항마다 충족, 일부 충족, 부족, 확인 필요를 표시하고 남은 날짜를 보여 줍니다.
- **목표 회사 비교**: 가고 싶은 회사의 공고와 내 스펙을 비교해 무엇을 더 준비할지 알려 줍니다.
- **지원 이력**: 어디에 지원했고 어떻게 됐는지 기록합니다.
- **공고 모으기**: 원할 때 공고를 새로 모아 데이터베이스에 쌓습니다. 채용 API가 잠깐 멈춰도 마지막으로 모은 공고로 답하고, 마감된 공고도 지우지 않고 남깁니다.

## 시작하기

Python 3.11 이상과 [Claude Code](https://code.claude.com/docs/en/setup)가 필요합니다. macOS에서만 실행해 봤습니다.

```bash
git clone https://github.com/gur221/job-prep-mcp.git
cd job-prep-mcp
python3.12 -m venv .venv          # 설치된 버전에 맞게 python3.11, python3.13 등으로
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

**공공기관 공고를 보려면** [공공데이터포털](https://www.data.go.kr/data/15125273/openapi.do)에서 활용신청을 하고, 받은 인증키를 `.env`의 `DATA_GO_KR_KEY=` 뒤에 넣습니다. 키가 없어도 민간기업 공고는 볼 수 있습니다.

### 웹 채팅으로 쓰기

```bash
claude auth login                 # 처음 한 번만
.venv/bin/python web.py
```

브라우저에서 http://127.0.0.1:8000 을 엽니다. 8000번을 이미 쓰고 있으면 `PORT=8001 .venv/bin/python web.py`로 켭니다.

이렇게 말해 보세요.

- "내 스펙을 하나씩 물어봐 줘"
- "갈 만한 회사 추천해 줘"
- "당근 공고랑 내 스펙 비교해 줘"

### 공고 새로 모으기

공고는 모아 달라고 할 때만 모읍니다. 처음 한 번은 공고를 처음 볼 때 저절로 모읍니다. 그다음부터는 아래 중 편한 방법을 쓰면 됩니다.

- 웹 채팅 왼쪽 위의 **새로 모으기**를 누릅니다.
- "공고 새로 모아 줘"라고 말합니다.
- `.venv/bin/python collect.py`를 실행합니다.

맥에서는 매일 8시와 18시에 저절로 모으게 할 수도 있습니다. 처음에는 꺼져 있고, `collect.py --schedule`로 켜고 `collect.py --unschedule`로 끕니다. 폴더를 옮기면 다시 켜야 합니다.

### Claude Code에서 MCP로 쓰기

이 폴더에서 `claude`를 실행하고, `job-prep` 서버를 쓸지 물으면 허용합니다. 연결 설정은 [.mcp.json](.mcp.json)에 들어 있습니다. 공고 카드와 그래프는 웹 채팅에서만 나옵니다.

## MCP 도구 12개

| 도구 | 하는 일 |
|---|---|
| `save_profile` | 내 스펙 저장 |
| `get_profile` | 내 스펙 보기 |
| `save_application` | 지원 이력 저장 |
| `list_applications` | 지원 현황 보기 |
| `collect_jobs` | 공고 새로 모으기 |
| `recommend_companies` | 실제 공고로 회사 추천 |
| `get_company_info` | 회사 정보 보기 |
| `analyze_gap` | 목표 회사와 내 스펙 비교 |
| `search_real_jobs` | 공공기관 공고 검색 |
| `get_real_job` | 공공기관 공고 자세히 보기 |
| `search_private_jobs` | 민간기업 공고 검색 |
| `get_private_job` | 민간기업 공고 자세히 보기 |

## 어떻게 동작하나요

```mermaid
flowchart TB
    B[브라우저] <--> W[web.py]
    W <--> C[Claude]
    C <-->|MCP| S[server.py]
    CC[Claude Code] <-->|MCP| S
    S --> P[스펙, 지원 이력]
    S --> D[(공고 DB)]
    A[공공, 민간 채용 API] -->|요청할 때 collect.py| D
```

`collect.py`가 모은 공고는 SQLite 파일 `data/jobs.db`에 쌓입니다. 공고마다 처음 본 때와 목록에서 사라진 때도 적어 둡니다.

추천은 두 단계로 합니다. 먼저 코드가 학력, 경력, 어학, 자격증, 기술을 비교해 후보를 고릅니다. 그다음 Claude가 공고 원문을 읽고 지원할 만한지 판단합니다. 카드의 마감일, 지역, 링크는 Claude가 쓰지 않고 공고 자료에서 그대로 가져옵니다.

| 파일 | 역할 |
|---|---|
| `server.py` | MCP 서버. 도구 12개가 여기 있습니다 |
| `interview.py` | 스펙 질문 15개 |
| `collect.py` | 공고를 모아 쌓고 꺼내기 |
| `store.py` | 공고 데이터베이스(SQLite)에 넣고 꺼내기 |
| `jobs_api.py`, `private_jobs.py` | 공공기관 공고와 민간기업 공고 가져오기 |
| `openings.py` | 두 공고를 같은 모양으로 모으고 순위 매기기 |
| `matching.py` | 공고 요건과 내 스펙 비교 |
| `web.py`, `web/` | 웹 채팅 서버와 화면 |
| `cards.py` | 웹 채팅에 공고 카드를 그리는 도구 |

## 공고는 어디서 오나요

- **공공기관**: 공공데이터포털의 [공공기관 채용정보 조회서비스](https://www.data.go.kr/data/15125273/openapi.do)
- **민간기업**: 회사들이 [Greenhouse](https://developers.greenhouse.io/job-board.html)로 공개한 공고 중 한국 근무 공고. 지금은 쿠팡, 당근, 크래프톤, 퓨리오사AI, 몰로코, 센드버드, 라이엇게임즈, 데이터브릭스, 데이터독, 애피어, 몽고DB, 클라우드플레어 12곳입니다.

Greenhouse를 쓰는 회사는 `private_jobs.py`의 `COMPANIES`에 한 줄 적으면 더할 수 있습니다.

## 알아 둘 점

- 민간기업은 위 12곳만 나옵니다. 사람인이나 점핏 같은 채용 사이트의 공고는 들어 있지 않습니다.
- 합격자 스펙 자료가 없어서 합격 가능성은 알려 주지 못합니다. 공고에 적힌 요건과 비교할 뿐입니다.
- 공고는 마지막으로 모은 때의 것이라 그 뒤에 바뀌거나 마감됐을 수 있습니다. 언제 모은 것인지는 웹 채팅 위쪽에 나옵니다. Claude가 잘못 읽을 수도 있으니 지원하기 전에 공고 원문을 꼭 확인하세요.
- 지난 공고는 모으기 시작한 날부터 쌓입니다. 그 전 공고는 없습니다.
- 스펙, 지원 이력, 대화, 모은 공고는 내 컴퓨터의 `data/` 폴더에 저장되고, 인증키가 든 `.env`와 함께 깃에서 제외됩니다. 다만 답을 만들 때 필요한 내용은 Claude로 전송됩니다.
- 웹 채팅은 이 컴퓨터의 Claude 로그인을 쓰고, 이 컴퓨터에서만 열립니다. 다른 사람도 쓰는 서비스로 만들려면 Claude API 키 방식으로 바꿔야 합니다.
