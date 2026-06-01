# OntoForge — 온톨로지 디스커버리 워크샵 도구

세일즈 디스커버리 단계에서 고객과 **대화하며 온톨로지를 실시간으로 만들고 검증**하는 로컬 도구.
합의된 온톨로지는 그대로 Amazon Neptune으로 승격(promote)하여 후속 기술 미팅으로 연결한다.

> **🚀 개발자가 아니어도 바로 쓰려면 → [`START_HERE.md`](./START_HERE.md)**
> AI 에이전트(Claude Code · Kiro · Amazon Q · Cursor)에 복붙 한 번이면 설치·실행·워크샵까지 자동.
> 에이전트 공통 지침은 [`AGENTS.md`](./AGENTS.md), 전체 운영 플레이북은
> [`.claude/skills/ontoforge-workshop/SKILL.md`](./.claude/skills/ontoforge-workshop/SKILL.md).

## 무엇을 하나
1. 대화에서 엔티티·관계·속성을 구조화 → **Kùzu(임베디드 property graph)** 에 실시간 반영
2. 스키마(T-Box) / 인스턴스(A-Box)를 **실시간 그래프로 시각화** (Cytoscape.js)
3. 고객 질문을 **openCypher로 검증** — "이 답이 진짜 그래프에서 나오네요"
4. 온톨로지 문서(Markdown, Obsidian 호환) 자동 생성
5. **Neptune 익스포트** (openCypher 스크립트 + Bulk Loader CSV)

자세한 설계·제약·범위는 [`PRD.md`](./PRD.md), 대화 스킬은 [`skills/WORKSHOP_SKILLS.md`](./skills/WORKSHOP_SKILLS.md) 참조.

### 워크샵 운영 (M2)
- **백지 시작**: 좌측 상단 `⟲ 백지` 버튼 → 새 고객 대화를 처음부터 쌓기
- **변경 모드**: 사이드바의 엔티티/관계 칩을 클릭하면 삭제(관련 관계 연쇄 삭제). 대화 중 "모의고사 추가하면?" 같은 변경이 실시간 반영
- **산출물 3종**: `📄 워크샵 산출물 3종 생성` 버튼 → `exports/report/`에 생성
  1. 워크샵 서머리 (엔티티·관계·검증 질의)
  2. AWS 구축 아키텍처 제안 (Neptune 규모 자동 추정 + 데이터 흐름 + 컴플라이언스)
  3. 데이터 준비 상태 (보유/미보유 분류, 준비도 %)
  4. **기술 미팅 인계서** — 확정 스키마, 적재용 익스포트 안내, 데이터 매핑 액션, 검증 포인트, 오픈 이슈
  - 포맷: Markdown + HTML + PDF(weasyprint) + docx(python-docx)
  - 인계 번들: 같은 폴더에 `neptune.cypher` + `bulk/*.csv`도 함께 생성 → 기술팀에 폴더째 전달

### 질의 실행 대상
현재 **로컬 Kùzu**에 실제 openCypher를 실행해 결과를 시각화한다. 리모트 Neptune
라이브 쿼리는 M3 예정(현재는 익스포트만).

## 빠른 시작

### Windows (PowerShell)
```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH="src"; $env:ONTOFORGE_FRESH="1"
uvicorn ontology_workshop.server:app --reload
# 브라우저: http://localhost:8000
```
> weasyprint는 Windows에서 GTK 런타임이 없으면 설치/실행이 까다로울 수 있다.
> 그 경우 PDF만 자동으로 건너뛰고(나머지 3포맷은 정상 생성), HTML 리포트를
> 브라우저에서 "인쇄 → PDF로 저장"하면 된다. 도구가 그렇게 안내한다.

### macOS / Linux
```bash
pip install -r requirements.txt

# 데모 데이터 시드 + 콘솔 출력
PYTHONPATH=src python src/seed_demo.py

# 워크샵 서버 (실시간 시각화 + 스킬 패널)
PYTHONPATH=src ONTOFORGE_FRESH=1 uvicorn ontology_workshop.server:app --reload
# 브라우저에서 http://localhost:8000
```

### 대화 스킬 (M1)
좌측 패널에서 고객 답변을 받아적고 스킬을 실행하면 엔티티·관계가 자동으로
그래프·시각화·문서에 반영된다. 추출 경로는 두 가지:
- `ANTHROPIC_API_KEY` 환경변수가 있으면 **Claude API(Sonnet)** 로 추출
- 없으면 **오프라인 규칙 기반 추출기**로 대체 (현장 데모 안정성)

오프라인 추출기 도메인 커버리지: 교육 / 미디어·엔터테인먼트 / 게임 / 스포츠 /
제조·하이테크 / 텔코 / 자동차 / 엔터프라이즈(복합기업·계열사 모델 포함).
한국어 입력은 영문 PascalCase 엔티티명(`학생→Student`, `차량→Vehicle` 등)으로
표준화된다. 추가 도메인은 `src/ontology_workshop/skills.py`의 `_ENTITY_HINTS`와
`_mock_relations`에 1줄씩 추가.

```bash
export ANTHROPIC_API_KEY=sk-ant-...   # 선택: API 추출 사용 시
```

## 아키텍처
```
대화(Claude+스킬) → 오케스트레이터(FastAPI) → Kùzu (단일 진실원천, openCypher)
                                          ├─ WebSocket → Cytoscape 시각화
                                          ├─ Markdown 문서
                                          └─ Neptune 익스포트
```

## 주요 제약 (PRD §6)
- 내부 모델은 **property graph 단일**. T-Box/A-Box는 UI에서 개념 분리.
- **OWL 추론은 범위 밖** — 필요 시 Cypher 규칙으로 흉내, 진짜 추론은 별도 트랙.
- 로컬 openCypher → Neptune은 **대부분** 호환(100% 아님). 적재·튜닝은 기술 미팅 단계.
- 워크샵은 고객 보안망 내 로컬 실행. 외부 통신은 Claude API 호출뿐.

## 라이선스
내부 PoC 용도.
