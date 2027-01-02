![birkin-mnemosyne - 에이전트를 위한 작은 다국어 메모리: 세 개의 노트 카드가 빛나는 실로 검색 렌즈에 연결된 모습](https://raw.githubusercontent.com/ashmoonori-afk/birkin-mnemosyne/main/docs/assets/hero.png)

# birkin-mnemosyne

[랜딩 페이지](https://birkin-mnemosyne.vercel.app/ko/)

birkin-mnemosyne은 개인 에이전트를 위한 로컬 Markdown 메모리입니다. 다국어
BM25 검색, 사용 기반 감쇠(decay)와 영역(zone) 우선순위, 그리고 결정적 실행기가
파일 작업 범위를 제한하는 공급자 이식형 큐레이션을 제공합니다. 코어는 런타임
의존성이 전혀 없고, 노트를 저장하거나 검색하는 데 모델이나 API 키가 필요하지
않습니다. 노트는 읽기, grep, diff가 가능한 형식 그대로 유지되며, 선택 사항인
MCP 서버가 볼트를 에이전트 클라이언트에 연결하고, 옵트인 의미 모드(opt-in
semantic mode)가 의미 기반 검색을 더해 줍니다.

## 0.9.1: 노트를 더 안전하게 고치고, Hermes에서도 고칠 수 있어요

노트를 업데이트할 때 직접 쓴 글이 잘리지 않고, 직접 추가한 `aliases`나 `status` 같은 머리말 항목도 그대로 남아요. Hermes에서 노트를 새로 만들 때 기존 노트를 덮어쓰지 않아요. 이제 Hermes에서 노트에 덧붙이거나 내용을 바꾸고, 검색을 넓히고, 노트를 INDEX에 등록할 수 있어요. `mnemosyne doctor`는 볼트 상태를 알려 주고, 원하면 같은 노트를 SQLite 파일 하나에 보관할 수도 있어요. 노트를 확인해 봐야 하는 경우는 [릴리스 노트](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/docs/releases/0.9.1.md)에 있어요.

## 0.9.0: Hermes에서 노트를 보관하고 되돌릴 수 있어요

Hermes 제공자에 `birkin_memory_forget`과 `birkin_memory_restore`가 생겼어요. 기본은 미리보기이고 `confirm=true`일 때만 노트를 `_archive`로 옮기거나 되돌리며, 파일을 지우지는 않아요. 검색과 순위는 그대로이고 Hermes 제공자는 여전히 API 키나 네트워크 없이 동작해요.

## 0.8.0: 다른 언어로 물어도 맞는 노트를 찾게 돕는 재정렬(켰을 때만).

`MNEMOSYNE_RERANK_API_KEY`를 넣으면 `recall()`(MCP 도구 `memory_kibitzer_candidates` 포함)의 후보 순서를 외부 판정 모델이 다시 매겨요. 번역한 질문으로도 찾으려면 `MNEMOSYNE_RERANK_TRANSLATOR`도 설정해야 해요. 번역 질문을 쓴 연구 환경에서 처음 보는 6개 언어 질문 1,432개 중 정답이 5위 안에 든 질문이 298개에서 1,028개로 늘었고(3.45배, 2026년 10월 25일 측정, PR #91), 키만 넣은 구성은 측정하지 않았어요. 질문 하나에 약 0.0081달러와 약 4초가 드는 것으로 추정되고, 키가 없거나 `MNEMOSYNE_RERANK=off`면 지금처럼 내 컴퓨터 안에서만 돌아요.

## 0.7.1: 중첩 폴더와 터미널 읽기

여러 단계로 나뉜 폴더의 Markdown 메모도 기본 검색에 포함됩니다. 공백이나
한글이 있는 폴더와 중첩된 가져오기를 그대로 사용할 수 있습니다. 숨김 파일,
캐시 폴더와 링크는 제외합니다. 영역은 전체 상대 폴더 경로를 사용하며,
보관할 때 원래 하위 경로를 유지하고 되돌리면 정확한 경로와 바이트를 복원합니다.
0.7.1은 파일 이름이 겹치면 가장 최근 파일만 선택했으며,
0.7.2는 나머지 파일도 상대 경로 키로 유지합니다.

배포된 패키지에서 읽기 전용 `search`, `list`, `show`, 반복 가능한 라벨 필터,
`--version`, 기록에 따른 `undo`를 사용할 수 있습니다. 터미널과 MCP는
문서에 적힌 같은 저장소 기본값을 사용합니다. 모델이 새로 필요해지거나
라벨이 검색 점수에 들어가지는 않습니다.

## 설치

Python >= 3.10이 필요합니다. PyPI에서 설치하세요:

```bash
pip install "birkin-mnemosyne==0.9.1"
```

체크아웃 상태에서 쓰는 개발·벤치마크 명령은 다음과 같습니다:

```bash
pip install -e .                 # 표준 라이브러리만 쓰는 코어
pip install -e ".[dev]"          # pytest, ruff
pip install -e ".[bench]"        # fastembed, numpy: 임베딩 베이스라인 전용
pip install -e ".[mcp]"          # 공식 MCP SDK와 서버
pip install -e ".[semantic]"     # 선택 사항인 의미 기반 검색
```

엑스트라는 모두 선택 사항입니다. `[bench]`는 임베딩 베이스라인을 재현할 뿐
의미 검색을 켜지 않습니다. 명시적인 의미 모드 준비는 아래를 참고하세요.

## 에이전트 사용자를 위한 빠른 시작

아래 명령은 0.9.1에 포함됩니다. 배포된 MCP 추가 패키지를 설치하면
소스 체크아웃 없이 에이전트에 연결할 수 있습니다.
코딩 에이전트에 기억을 연결하고, 무엇을 저장했는지 터미널에서 확인하세요:

```bash
pip install "birkin-mnemosyne[mcp]==0.9.1"
claude mcp add --scope user mnemosyne -- mnemosyne-mcp --vault ~/mnemosyne

# 새 에이전트 세션을 열고 "Release checklist"라는 제목으로
# 릴리스 체크리스트 메모를 저장하도록 요청한 뒤 아래에서 확인하세요.
mnemosyne --version
mnemosyne --vault ~/mnemosyne search "릴리스 체크리스트"
mnemosyne --vault ~/mnemosyne list
mnemosyne --vault ~/mnemosyne show release-checklist
```

다른 클라이언트(Claude Desktop, Cursor, Codex CLI, IDE)는
[MCP 서버 섹션](#mcp-서버claude-code-claude-desktop-codex-cli-cursor)을 보세요.
`search`, `list`, `show`는 MCP 도구 `memory_search`, `memory_list`,
`memory_get_note`와 같은 필드의 JSON을 출력합니다. 읽기 전용이라 사용 기록으로
세지 않으므로 사용 빈도 순위를 바꾸지 않습니다. 없는 메모를 `show`하면 종료 코드
1, 존재하지 않는 볼트 폴더는 종료 코드 2이며 폴더를 만들지 않습니다.

`search`나 `list`에 `--label namespace:value`를 붙이면 라벨로 좁힐 수 있습니다.
여러 번 지정하면 모든 라벨을 가진 메모만 선택합니다(AND). 순위 계산이나
페이지 나누기 전에 필터링하며, `list`의 `label_counts`는 현재 페이지가 아닌
조건에 맞는 전체 메모의 라벨 수를 반환합니다.

0.9.1부터 읽기 전용 상태 보고서 `mnemosyne doctor`가 있고, `mnemosyne search`는
반복 가능한 `--synonym`, `--keyword`, `--related` 플래그와 `--note-line`을 받습니다.
또한 `--temporal`, `--anchor`(별칭 `--time-anchor`)와 아래 네 가지 날짜 필터를
받습니다. 자세한 내용은
[시간 검색과 날짜 필터](#시간-검색과-날짜-필터선택)를 보세요.
`doctor`는 노트 수, INDEX 라우트, 용량, 오래된 노트를 JSON으로 보고하며, 켜진
INDEX에 고아 문서·대상 없는 라우트·무결성 오류가 있거나 용량 예산 또는
슈퍼세션 무결성 문제가 있으면 종료 코드 1을 반환합니다. 또한 읽기 전용
`supersession` 섹션(개수, 레거시 표시 개수, 무결성 문제)을 담습니다. 검색 플래그는 검색 시점에 쿼리 확장에서 설명하는
선택적 확장과 같습니다.
`--graph`는 아래의 위키링크 그래프 확장 절에서 설명하는 구조적 확장을 켭니다.

외부 Markdown 파일의 확장자는 대소문자를 구분하지 않습니다(`.md`, `.MD`, `.Md`).
가져오기의 `.txt`, `.json`도 동일하며 원래 파일명과 원문 바이트를 보존합니다.
점으로 시작하는 숨김 파일은 일반 메모 검색에서 제외하며, 공개된 zone 폴더
안의 숨김 파일도 제외합니다.

모든 `mnemosyne` 명령은 같은 순서로 볼트를 찾습니다: `--vault`(명령 이름 앞이나
뒤), 없으면 `$MNEMOSYNE_VAULT`, 없으면 `mnemosyne-mcp`와 같은 기본값
`~/.birkin-mnemosyne/vault`. `init`만 마지막 단계에서 현재 폴더를 씁니다. 셸이
`~`를 따옴표 안에 남겨도 홈 폴더로 확장합니다. `MNEMOSYNE_VAULT`를 한 번
설정하면 터미널과 MCP 서버가 `--vault`를 반복하지 않아도 같은 볼트를 씁니다.

## 첫 실행 (First run)

v0.7.0부터 `mnemosyne init`은 파일을 바꾸지 않고 첫 정리 계획을
보여줍니다. 표준 라이브러리만 쓰는 코어로 오프라인에서 동작하며 모델이나 API
키가 필요하지 않습니다:

```bash
mnemosyne init --vault my_vault
mnemosyne init --vault my_vault --apply

# 외부 Markdown을 가져올 때는 적용 명령에도 같은 옵션을 넣으세요.
mnemosyne init --vault my_vault --import ./markdown_export
mnemosyne init --vault my_vault --import ./markdown_export --apply
```

`--vault`를 생략하면 `$MNEMOSYNE_VAULT`가 있을 때 그 폴더를, 없으면 현재 폴더를
사용합니다. JSON 출력의 `vault` 키에 실제로 작업한 절대 경로가 나옵니다. 기존
`mnemosyne-index --vault my_vault init`도 같은 진입점을 사용합니다.
JSON 출력에는 계획과 메모·주제 수, INDEX 토큰 추정치, 경고, 검증 상태가
나옵니다. 미리보기는 `planned`이며, 적용 후에는 상주 INDEX를 독립적으로
검증하고 드리프트를 확인합니다. 모든 메모가 하나의 시작 번들에 들어간다는
뜻은 아닙니다.

중복과 겹침·충돌 가능성이 있는 후보를 보고하지만 어느 쪽이 맞는지 정하거나
자동으로 병합·보관·삭제하지 않습니다. 빠진 `title`, `type`, `tags`는 기존의
바이트 단위 검토 저널을 통해 보완하며 기존 필드와 본문 바이트를 보존합니다.
해석이 불분명한 헤더와 분할 영수증에 묶인 바이트는 경고와 함께 유지합니다.
출력에 `undo_transaction`이 있으면
`mnemosyne --vault my_vault undo --transaction <undo_transaction>`
(또는 `Consolidation(vault).undo(transaction_id)`, `memory_review_undo` 도구)로
원래 메모 바이트를 복구할 수 있습니다. 같은 명령으로 적용된 handoff fold나
검토 답변도 되돌릴 수 있습니다.
추가된 가져오기 파일·주제 목차·INDEX 경로는 되돌린 뒤에도 남습니다.

주제 문서는 태그, 원래 폴더, 메모 유형으로 묶은 결정적인 원문 링크 목차입니다.
원문마다 목차와 별도로 읽기 경로가 등록됩니다. 기존 별칭을 유지하며,
큰 INDEX는 기존의 완전한 주제 목차를 사용하거나 UTF-8 바이트/4 예산 초과를
경고할 뿐 경로를 버리지 않습니다. `--max-tokens`로 경고 예산을 바꿀 수 있습니다.
변경 없는 재실행은 결과물을 재사용하고 새 저널을 만들지 않습니다.
바뀐 대상 파일은 덮어쓰지 않고 거부하며 미완료 저널은 체크된 복구가 먼저 필요합니다.

## 30초 사용법

```python
from birkin_mnemosyne import VaultMemory

mem = VaultMemory({"vault_path": "my_vault"})
mem.write_note(
    "Ingress DNS",
    "nginx ingress resolves service DNS; allow HTTPS through the firewall.",
    zone="devops",
)
for hit in mem.dex.search("ingress dns"):
    print(hit)
# 검색 후보마다가 아니라 에이전트가 실제로 쓴 노트를 강화합니다.
mem.dex.record_access("ingress-dns")
```

기존 볼트라면 `Mnemosyne("my_vault")`를 만들고 `refresh()`를 호출한 뒤
`search(query)`를 쓰세요. 유니코드 정규화, 악센트 폴딩, 라틴 접두사 어간,
한글·한자·가나 바이그램이 다국어 어휘 매칭을 지원합니다. 파일 변경은
인덱스에 반영됩니다. 라이브러리를 통해 쓴 노트는 즉시 검색되며, `search()`는
라이브러리 밖(예: Obsidian)에서 생긴 편집을 2초에 최대 한 번 확인합니다
(`refresh()`는 즉시 확인). 압축 캐시는 다시 만들 수 있고, 사용
이력은 따로 유지됩니다. 사용 감쇠와 영역 활동이 순위를 조정합니다.

### 검색 시점에 쿼리 확장(선택)

매칭은 어휘 기반이라 노트와 다르게 표현된 질문은 놓칠 수 있습니다. 호스트
모델은 검색할 때 자신의 쿼리를 스스로 넓힐 수 있습니다. 아무것도 저장되지
않고 인덱스도 건드리지 않으며, `expansions` 없이 검색하면 이전과 같은
순위를 냅니다:

```python
mem.search(
    "why can't the pods find each other by name",
    expansions={
        "synonyms": ["service discovery", "name resolution"],  # 가중치 0.75
        "keywords": ["Namensauflösung", "Dienst"],   # 0.75: 다른 언어(들)
        "related": ["ingress", "firewall"],                    # 0.4
        "note_line": "The ingress resolves service DNS names.",  # 0.4
    },
)
```

쿼리 자체 단어의 가중치는 1.0이며, 그 단어를 모두 포함한 노트가 1위를
유지합니다. MCP에서는 같은 네 필드가 `memory_search`의 파라미터입니다. 0.9.1부터
`mnemosyne search`도 같은 네 필드를 반복 가능한 `--synonym`, `--keyword`,
`--related` 플래그와 `--note-line`으로 받습니다.
벤치마크 테스트 분할(10,000개 노트)에서 질문만 본 두 모델이 쓴 확장이
패러프레이즈 MRR을 0.204에서 0.981과 0.952로 올렸습니다. 질문과 확장 모두
모델이 작성했으므로 상한선으로 읽어 주세요:
[검색 시점 쿼리 확장](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/RESULTS.md#latest-main-replay-2026-10-11).

### 위키링크 그래프 확장(선택)

검색은 선택적으로 볼트 자체의 `[[wikilinks]]`를 세 번째 결정적 구조 검색
갈래로 따라갈 수 있습니다. 기본값은 꺼져 있으며 `graph=True`
(또는 `graph: true` / `--graph`)가 없으면 검색은 이전과 정확히 같은
페이로드, 점수, 순서를 반환합니다. 의미 기반 개체 그래프가 아닙니다: 모델,
임베딩, 네트워크를 쓰지 않고 인덱스에서 그래프를 읽기만 하며 노트나 저장된
링크를 절대 쓰지 않습니다.

```python
for hit in mem.search("quokka habitat", graph=True):
    print(hit["title"], hit.get("retrieval"))
```

순위 방식(상수는
[`graph_retrieval.py`](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/birkin_mnemosyne/graph_retrieval.py)에
있습니다):

- 씨앗은 어휘 상위 `GRAPH_SEED_LIMIT=8`개 후보입니다. 어휘 씨앗이 없으면
  그래프 결과를 지어내지 않습니다. 활성 노트의 바깥 링크와 안쪽 링크를
  최대 `GRAPH_DEPTH=2`홉까지 따라가며, 두 번째 홉부터 경로 점수에
  `GRAPH_HOP_DECAY=0.5`를 곱합니다. 같은 노트에 닿는 여러 씨앗 경로의 점수는
  누적됩니다.
- 직접 쓴 `[[links]]`, `write_note(links=...)`, `add_link`, 명시적 큐레이션
  `link` 작업 같은 수동 링크와 기존 링크는 `GRAPH_MANUAL_WEIGHT=1.0`입니다.
  앞으로 큐레이션이 만드는 밀집 영역 링크는 HTML 주석 표시
  `<!-- birkin:auto-link -->`를 달고 `GRAPH_AUTO_WEIGHT=0.25`가 됩니다.
  표시가 생기기 전에 쓰인 기존 밀집 링크는 손으로 쓴 링크와 구별할 수 없으므로
  일반 1.0 가중치를 유지하며, 분류하려고 기존 파일을 다시 쓰지 않습니다.
  이 표시는 출처 표시용일 뿐입니다: Markdown 파일과 노트 전체 읽기에는 남지만
  `scoring_text`가 인덱싱 전에 제거하므로 그 단어들은 검색어·문서 길이·요약·
  검색 스니펫·의미 벡터에 들어가지 않습니다. 다른 HTML 주석과 위키링크는 계속
  검색되며, `birkin`이나 `auto link`를 검색해도 표시된 노트가 나오지 않습니다.
- 확장은 제한됩니다: 노드당 가장 강한 이웃 최대 `GRAPH_MAX_FANOUT=32`개,
  프런티어 노드 최대 `GRAPH_MAX_FRONTIER=64`개, 반환 후보 최대
  `GRAPH_MAX_CANDIDATES=64`개이며 동점 규칙은 결정적입니다. 순환도 끝납니다.
- 그래프 순위는 상호 순위 융합(RRF)으로 가중치 `GRAPH_WEIGHT=0.5`를 받습니다.
  어휘 가중치 1.0보다 낮고 선택적 의미 갈래(`SEM_WEIGHT`) 옆에 붙는데,
  그래프 전용 히트를 다시 정렬할 모델이 없기 때문입니다. 그래프에만 나오는
  히트는 0이 아닌 양의 RRF 점수를 받습니다. 원래 질의 단위를 모두 가진 노트는
  전체 일치 고정(full-cover pin)과 어휘 순서를 그래프 전용 이웃보다 앞에
  유지합니다.
- 그 검색에서 보이고 라벨 조건을 만족할 노트만 순회하거나 반환합니다.
  `zone`, `include_archive`, 만료, `labels`와 기본 슈퍼세션 제외를 지킵니다.
  슈퍼세션 노트는 `include_superseded=True`가 아니면 그래프 씨앗이나
  그래프 전용 이웃이 되지 않으며, 포함되면 `retrieval` 옆에 상태 필드도
  붙습니다. 그래프는 이 필터들을 우회하지 않습니다.

`graph=True`일 때만 각 히트에 `retrieval` 객체가 추가되고 여기에
`lexical_rank`, `graph_rank`, `graph_score`, `graph_hops`, `graph_from`이
들어갑니다(해당 히트에 적용되지 않는 필드는 `null`). MCP에서는
`memory_search`에 `"graph": true`를, Hermes에서는 `birkin_memory_search`에
`graph=true`를 넘기며, CLI 플래그는 `mnemosyne search "query" --graph`입니다.
옵션은 각 호스트 경계에서 엄격한 불리언입니다. 회상 토큰 예산은 완전한
히트를 측정하므로 추가된 `retrieval` 메타데이터도 자동으로 셉니다.

이 기능은 선택적 구조 확장이며 벤더 데이터에서 얻은 회상 개선 주장이 아닙니다.
기본 검색 벤치마크 말뭉치에는 위키링크가 없으므로
`benchmarks/retrieval/bench_graph.py --graph`는 그곳에서 `bm25`와
`bm25-graph`에 같은 MRR/R@5를 보고합니다(차이 예상 없음).
`tests/test_graph_retrieval.py`의 결정적 fixture는 `graph=True`일 때만
그래프 전용 이웃을 찾고 `graph=False`일 때는 찾지 않으며 전체 일치 순서가
보존됨을 보여 줍니다.

유지보수자가 같은 972개 ML6 테스트 질문에 링크를 추가해 독립적으로
측정했습니다(같은 972개 ML6 질문에 대한 유지보수자 측정이며, 저희 벤치마크
실행이나 보편적 보장이 아닙니다): 링크가 없는 1,000개 노트에서는 그래프를
켜도 꺼짐과 같은 `0.712` R@5였고, 노트마다 주제 링크가 3개일 때 R@5가
`0.710`에서 `0.721`로, MRR이 `0.636`에서 `0.650`으로 올랐으며, 무작위 링크가
3개일 때 R@5는 그래프 꺼짐 `0.713`에서 켜짐 `0.710`이었습니다. 그래프를 켜면
질의당 지연이 1,000개 노트에서 약 `1.1` ms에서 `10.4` ms로, 10,000개
노트에서 `39` ms에서 `108` ms로 늘었습니다. 이득은 작고 링크가 주제와 맞을
때만 나타납니다. 질의 사이 인접 리스트 캐싱은 향후 후속 작업으로 가능하지만
여기서는 구현하지 않았습니다.

### 회상 토큰 예산(선택)

순위가 매겨진 회상 결과에는 선택적인 결정적 토큰 예산을 적용할 수 있습니다.
기본값은 꺼져 있고 `max_tokens`가 없으면 모든 표면이 이전과 똑같은 페이로드와
순서를 반환합니다. 추정치는 저장소가 선언한 `ceil(UTF-8 bytes / 4)`로, 스니펫만이
아니라 메타데이터를 포함한 반환 히트 전체의 정규(canonical) JSON(키 정렬,
구분자 압축, UTF-8)을 잽니다. 모델 토크나이저가 아닌 보수적인 바이트 기반
추정치입니다. 순위는 보존되고 반환 히트는 통째로 유지됩니다. 남은 예산에 들어가지
않는 히트는 건너뛰므로 뒤의 더 작은 히트가 들어갈 수 있고, 아무 히트도 들어가지
않으면 1순위 히트를 통째로 반환하며 `over_budget`으로 표시합니다. `budget`
메타데이터는 `max_tokens`, `used_tokens`, `omitted`, `truncated`(`omitted > 0`),
`over_budget`(`used_tokens > max_tokens`), `estimator`(`ceil(UTF-8 bytes / 4)`)를
보고합니다.

- MCP `memory_search`는 선택적 `max_tokens`(엄격한 정수 1~200000)를 받습니다.
  생략하거나 null이면 정확히 `{"results": hits}`를 반환하고, 예산을 지정하면
  `budget` 메타데이터를 더해 들어간 히트만 남깁니다.
- CLI `mnemosyne search "query" --max-tokens N`은 플래그를 준 경우에만 출력 JSON에
  같은 `budget` 객체를 더합니다(1~200000, 잘못된 값은 종료 코드 2). 플래그가 없으면
  페이로드 키와 결과가 그대로입니다.
- Hermes `birkin_memory_search`는 선택적 `max_tokens`(정수 또는 null,
  1~200000)를 받습니다. 예산을 지정했을 때만 `budget`을 더하며, 생략하거나 null이면
  기존 `{"success": true, "results": hits}` 모양 그대로입니다. JSON 스키마의
  `additionalProperties: false`도 유지합니다.
- Hermes의 기존 순위 기반 어휘 prefetch(관리 INDEX가 꺼져 있고 handoff
  컨텍스트도 없을 때만)는 `VaultProvider(prefetch_max_tokens=N)` 또는 환경 변수
  `MNEMOSYNE_PREFETCH_MAX_TOKENS=N`으로 따로 켭니다. 생성자 키워드가 우선하며,
  잘못된 값(잘못된 환경 변수 문자열 포함)은 provider 생성 시 `ValueError`를 냅니다.
  패킹이 히트를 생략하거나 예산을 넘는 1순위 히트를 통째로 반환하면 유효한 JSON
  히트 뒤에 보이는 트레일러가 붙습니다:
  `\n[recall budget: estimated_tokens=<used>, max_tokens=<budget>, omitted=<count>]`.
  옵션이 없거나 모든 히트가 들어가면 prefetch 문자열은 바이트 단위로 그대로입니다.

예산은 완전한 읽기에 적용되지 않습니다. 시작 번들, 상주·주제 INDEX 뷰, 등록이
반환하는 INDEX, handoff prefetch는 예산과 무관하게 완전하며 자르지 않고 경고합니다.
특히 Hermes `prefetch`는 `prefetch_max_tokens`가 설정되어도 관리 INDEX가 켜져
있으면 완전한 `StartupReader` 번들을, handoff 컨텍스트가 있으면 완전한 handoff
번들을 그대로 반환합니다. 예산이 있는 순위 뷰가 필요하면 검색에 `max_tokens`를
주거나, 너무 큰 완전 번들은 호스트의 spill 처리를 쓰세요. 자세한 내용은
[Hermes 회상 예산 안내](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#optional-recall-budget)를
보세요.

Python 호출자는 같은 순수 결정적 패커를 직접 쓸 수 있습니다:

```python
from birkin_mnemosyne.token_budget import canonical_json_tokens, pack_items

packed = pack_items(hits, max_tokens=500, cost=canonical_json_tokens)
print([hit["slug"] for hit in packed.items], packed.metadata())
```

### 시간 검색과 날짜 필터(선택)

기본 검색은 예전처럼 어휘 기반입니다. 표준 라이브러리만으로, 모델이나 자연어
이해 없이 달력 날짜로 검색할 수 있도록 결정적이고 선택적인 두 가지 기능이
추가되었습니다.

**구조화된 날짜 필터.** `Mnemosyne.search`와 `VaultMemory.search`는 선택적
`created_after`, `created_before`, `updated_after`, `updated_before`를
받습니다. MCP `memory_search`, Hermes `birkin_memory_search`, CLI
`mnemosyne search --created-after/--created-before/--updated-after/--updated-before`도
같은 필터를 전달합니다. 값은 엄격한 `YYYY-MM-DD` 문자열이며 노트 머리말
`created` / `updated`의 UTC 달력 날짜에 대한 양 끝 포함 경계입니다. 날짜만
있으면 그 날짜를 유지하고, 타임스탬프는 먼저 UTC로 정규화하며, 시간대가 없는
타임스탬프는 UTC로 간주합니다. UTC 변환이 `0001-01-01..9999-12-31` 범위를
벗어나는 오프셋 ISO 날짜시간(예: `0001-01-01T00:00:00+09:00`,
`9999-12-31T23:59:59-09:00`)은 예외를 내지 않고 누락·잘못된 날짜로 취급되어
날짜 필터나 시간 레그에 절대 일치하지 않으며 일반·시간·필터 검색을 중단시키지
않습니다. 필터는 서로 AND이고 라벨, zone, 보관, 만료, 슈퍼세션 상태와도
AND로 결합되며 후보를 자르기 전에 적용됩니다 — 의미 엔진의 상위 100개 절단도
포함하므로 최근 일치 노트보다 점수가 높은 오래된 노트가 많아도 최근 노트를
가리지 못합니다. 같은 가시성·자격 규칙(라벨, 날짜 경계, 보관 범위/
`include_archive`, 만료, zone, `include_superseded=True`가 아닌 한 기본
제외되는 슈퍼세션 상태)이 어휘·의미·시간 후보에 각 레그의 절단 전에
적용되어, 보관·만료·슈퍼세션되었거나 영역 밖인 노트가 후보 자리를 차지해
보이는 결과를 가리지 못합니다. 해당 필드가 없거나 형식이
잘못된 노트는 요청된 경계에 절대 일치하지 않습니다. 문자열이 아니거나
형식이 틀리거나 존재하지 않는 날짜는 코어에서 인덱스 갱신이나 조회 전에
`ValueError`를 내며, MCP·Hermes·CLI 표면은 검색 전에 도구 오류나 종료 코드
2로 거부합니다. 날짜 필터만으로는 시간 검색 레그가 켜지지 않으며, 조건에
맞는 노트의 기존 점수·동점 규칙·순서를 바꾸지 않습니다(예: `updated_before`로
최신 노트를 제외해도 남은 노트끼리는 기존 어휘 순서를 유지). 경계가 없으면
검색 페이로드와 순서는 정확히 그대로입니다.

시간 요청·날짜 경계·의미/그래프 레그·확장이 없는 일반 어휘 검색은 컷 우선
빠른 경로를 유지합니다. 값싼 라벨·슈퍼세션 자격 판정을 `CAND` 절단 전에
적용하고, 보관·만료·zone 가시성은 절단된 후보에만 확인하며, 요청한 수보다
보이는 히트가 적을 때만 `CAND` 크기 묶음으로 후보 풀을 넓힙니다. 그래서 일반
검색은 main과 같은 결과·점수·순서·가시성 확인 횟수를 유지하면서, 보관·만료·
영역 밖 잡음 뒤에 밀린 활성 노트도 잃지 않습니다.

**시간 검색 레그.** `temporal=True`(MCP/Hermes `temporal: true`, CLI
`--temporal`)를 주면 상호 순위 융합(RRF)에 참여하는 선택적 시간 레그가
켜집니다. 쿼리에서 아래 영어·이탈리아어 표현만 단어 경계와 대소문자 무시로
찾으며, 기준 달력 날짜에 상대적으로 해석합니다:

| 쿼리 표현 | 양 끝 포함 구간 |
|---|---|
| 쿼리에 포함된 ISO 날짜 `YYYY-MM-DD` | 그 하루 |
| `today` / `oggi` | 기준 날짜 |
| `yesterday` / `ieri` | 기준 날짜 전날 |
| `this week` / `questa settimana` | 기준 주의 월요일~일요일 |
| `last week` / `settimana scorsa` | 이전 주의 월요일~일요일 |
| `last N days` / `ultimi N giorni` | 기준 날짜로 끝나는 N일(포함), N은 1..365만 |
| `this month` / `questo mese` | 기준 날짜의 달력 월 |
| `last month` / `mese scorso` | 이전 달력 월 |

주는 월요일에 시작하고 달은 윤년 날짜까지 포함한 실제 달력 월입니다. 여러
표현이 있으면 쿼리에서 가장 먼저 나오는 것이 이기고, 같은 위치면 더 긴 표현이
이깁니다. 존재하지 않는 ISO 날짜, 정수가 아니거나 범위를 벗어난 N, 목록에
없는 표현은 구간을 만들지 않습니다. 이것은 정해진 표현 인식일 뿐 완전한
자연어 시간 이해가 아닙니다. 예를 들어 `a few days ago`, `in March`,
`l'altro ieri`는 해석하지 않습니다. `time_anchor`(코어: date, datetime 또는
ISO 문자열; MCP/Hermes/CLI: ISO 날짜 또는 날짜시간 문자열; CLI `--anchor` /
`--time-anchor`)로 호스트가 `now` 대신 신뢰하는 기준 시각을 넘길 수 있습니다.
시간대가 있는 datetime은 UTC로 변환하고 없는 값은 UTC로 간주합니다. 앵커는
시간 표현 파싱에만 쓰이고 `now`는 계속 순위용 시계입니다.
`temporal=True`여도 인식된 표현이 없으면 시간 레그가 없으며 점수, 순서,
페이로드가 기본 검색과 똑같습니다.

달력 산술이 `0001-01-01..9999-12-31` 범위를 벗어나는 인식된 표현은
`ValueError`를 냅니다 — 예를 들어 `time_anchor="0001-01-01"`에 `yesterday` 또는
`last week`, `time_anchor="9999-12-01"`에 `this month`입니다. MCP는 도구
오류, Hermes는 잘못된 인자 오류로 매핑하고 CLI는 검색 전에 종료 코드 2로
끝납니다. 잘못된 날짜로 감싸거나 조용히 버리지 않습니다. 표현 가능한 경계
날짜의 정상 구간(예: 양 극단 날짜의 `today`)은 계속 동작합니다. UTC 변환이
그 범위를 벗어나는 오프셋 `time_anchor` 문자열이나 aware datetime(예:
`0001-01-01T00:00:00+09:00`, `9999-12-31T23:59:59-09:00`)도 명확한
`ValueError`를 내며, 앵커는 표현 파싱 전에 검증되므로 `temporal=False`여도
마찬가지입니다. MCP는 도구 오류, Hermes는 잘못된 인자 오류로 매핑하고 CLI는
트레이스백 없이 종료 코드 2로 끝납니다. 정상 오프셋과 시간대 없는 날짜시간은
그대로입니다.

구간이 감지되면 활성·가시 노트(라벨, zone, 보관 범위/`include_archive`, 만료,
날짜 필터 모두 적용) 중 `created` 또는 `updated`의 UTC 날짜가 양 끝 포함
구간 안에 있는 노트가 시간 순위 목록을 이룹니다. 노트의 `temporal_date`는
구간 안에 있는 `created`/`updated` 날짜 중 가장 최신값이고, 레그는
`temporal_date`가 최신인 순서로 정렬하고 같으면 키 오름차순으로 동점을
처리하며, 자격 필터 뒤 `FUSE_DEPTH=100`에서 자릅니다. 이 목록은 어휘 레그
(가중치 1.0), 선택적 의미 레그(0.4, 한자/가나 위주 쿼리는 1.0), 선택적 그래프
확장 레그(`graph=True`일 때 `GRAPH_WEIGHT=0.5`)와 함께 RRF 레그가 되며
`TEMPORAL_WEIGHT=1.0`으로 어휘 투표와 같은 무게를 가집니다.
따라서 쿼리 단어가 전혀 없는 시간 전용 노트도 `temporal=True`일 때만 RRF
점수로 반환될 수 있고, 라벨·zone·날짜 필터를 우회하지 못합니다. 쿼리의 모든
원래 단위를 포함하는 노트는 기존처럼 완전 어휘 일치 고정 규칙으로 시간
전용·의미 전용 결과보다 앞에 섭니다. 날짜 필터만으로는 이 레그가 켜지지 않고,
목록에 없는 표현으로 날짜를 지어내지 않습니다.

구간이 감지되면 반환되는 모든 히트에 `temporal_rank`(잘린 시간 레그에서 1부터
시작하는 위치, 다른 레그에서만 온 히트는 `null`), `temporal_date`(ISO 날짜 또는
`null`), `temporal_window`(`{"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}`, 양 끝
포함)가 추가됩니다. 기능이 꺼져 있거나 구간이 감지되지 않으면 이 필드들이
없어서 기존 페이로드가 그대로 유지됩니다. `VaultMemory.search`,
`FileStore.recall`, `SqliteStore.recall`, `ReadOnlySqliteStore.recall`, MCP
`memory_search`, Hermes `birkin_memory_search`, CLI `mnemosyne search`가 같은
옵션을 전달하며, 선택적 토큰 예산은 추가 필드를 포함한 완전한 시간 히트를
자동으로 셉니다. 검색과 시간 레그는 사용 기록을 남기지 않습니다.

선택적인 합성 마이크로 벤치마크(생성 노트 240개, 질문 단어가 노트 본문에
전혀 없는 지원 시간 쿼리 17개)에서 기본 레그는 17개 모두 0건, 시간 레그는
17개 모두 히트 총 132건을 반환했고 모두 예상 구간 안에 있었습니다. 이는
합성 픽스처에서 메커니즘만 보여 줄 뿐 실제 볼트 품질이나 다른 업체 제품과의
비교가 아닙니다. 자세한 내용은
[시간 마이크로 벤치마크 안내](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/temporal/README.md)를
보세요.

## 언어를 넘는 회상 재정렬(호스팅 모델, 키를 넣으면 켜짐)

질문과 다른 언어로 쓴 노트도 찾아 줍니다. 판정 모델 키를 설정하면
`KibitzerAdapter.recall()`과 MCP 도구 `memory_kibitzer_candidates`가 자동으로
재정렬합니다. 키가 없으면 아무것도 밖으로 보내지 않고 평소 BM25 순위를 돌려줍니다.
`select()`, `search()`와 표준 라이브러리 코어는 모델을 부르지 않습니다.

```bash
export MNEMOSYNE_RERANK_API_KEY=...        # OpenGateway 키. 넣으면 재정렬이 켜짐
export MNEMOSYNE_RERANK_TRANSLATOR=api     # 선택: 영어·한국어 번역 질의 추가
export MNEMOSYNE_RERANK=off                # 끄기 스위치. 키보다 우선
```

```python
from birkin_mnemosyne import KibitzerAdapter

result = KibitzerAdapter("my_vault").recall("클러스터 오토스케일러는 언제 노드를 추가하나요?")
print(result.selector, result.fallback)    # 재정렬이 돌면 "crosslingual-rerank", None
for hit in result.candidates:
    print(hit.path, hit.score)             # 점수는 낮을수록 좋음
```

| 설정 | 효과 |
|---|---|
| `MNEMOSYNE_RERANK_API_KEY` | 호스팅 판정 모델(OpenGateway의 `sionic-ai/jev-omni`)을 켭니다. 일반 `OPENGATEWAY_API_KEY`는 일부러 읽지 않습니다. 다른 도구용으로 넣어 둔 키 때문에 노트가 전송되는 일을 막기 위해서입니다. |
| `MNEMOSYNE_RERANK_TRANSLATOR` | 질의의 영어·한국어 번역을 만들 `get_completer` 공급자(`claude`, `codex`, `api`, `gemini`, `local`). 측정한 구성은 번역 질의를 썼습니다. 이 설정이 없으면 원래 질의만으로 재정렬하며, 이 방식은 측정하지 않았습니다. |
| `MNEMOSYNE_RERANK=off` | 끄기 스위치(`0`, `false`, `no`도 됨). 아무것도 보내지 않고 경고도 남기지 않습니다. 한 번만 끄려면 `recall(rerank=False)`. |
| `MNEMOSYNE_RERANK_TIMEOUT` | 판정 요청 하나의 제한 시간(초). 기본 30. |

코드에서 클라이언트를 직접 넘길 수도 있습니다: `KibitzerAdapter(vault, decide=..., complete=...)`.

**기존 순위로 돌아가는 경우.** `recall()`은 BM25 순위를 돌려주고 이유를
`result.fallback`에 적습니다.

- `no-key`: 키가 없음. 어댑터마다 경고 한 번.
- `error`: 판정·번역 요청이 실패했거나, 시간을 넘겼거나, 응답 형식이 틀렸거나,
  설정값이 잘못됨. 그 호출에 경고 한 번. 일부만 재정렬한 결과는 절대 돌려주지
  않고, 첫 실패 뒤 대기 중인 요청은 취소합니다.
- `off`, `disabled`: 끄기 스위치가 켜짐. 경고 없음.
- `limit`: 재정렬은 노트 다섯 개를 남기므로, 5보다 큰 limit은 요청 없이 BM25를 씁니다.

실패하면 기존 순위 대신 `RerankError`를 받고 싶다면
`select_crosslingual(query, decide=..., views=...)`를 그대로 쓸 수 있습니다.

**보내는 내용.** 판정 모델에는 원래 질의와, 후보 노트마다 설명과 1,500자 발췌만
보냅니다. 번역 요청에는 질의만 보냅니다. `system/`, `_archive/`, 만료된 노트,
이미 보여 준 노트와 제외한 경로는 보내기 전에 빠지고, 비밀값처럼 보이는 문자열은
일반 회상과 같이 가립니다. 자동 재시도는 없습니다.

**순위를 정하는 방법.**

1. 원래 질의와 번역 질의마다 BM25와 TF-IDF 코사인으로 상위 32개 노트를
   가져옵니다. 원래 질의의 결과를 앞에 두고 중복은 뺍니다.
2. 판정 모델이 카드를 최대 8장씩 묶어 점수를 매깁니다. 판정 모델에는 원래
   질의만 보냅니다.
3. 두 검색 방식의 점수를 평균해 다섯 개를 남깁니다.
4. 다섯 개의 모든 쌍을 양쪽 순서로 비교하고, 순서 영향을 상쇄한 선호 합으로
   정렬합니다. 완전히 같으면 3단계 순서를 지킵니다.

연구와 같이 판정 요청은 동시에 최대 다섯 개까지 보냅니다.

**확인된 결과(처음 보는 검증 세트, 2026년 10월 25일).** 연구 실행기로 6개
언어(zh, ja, ko, es, fr, en) 새 질문 1,440개를 한 번 측정했습니다. 절반은 같은
언어, 절반은 다른 언어 문서를 찾는 질문입니다. 방법을 고를 때 쓴 질문과 번호·
문장이 하나도 겹치지 않습니다. 채점 전에 번역 품질 검사를 통과하지 못한 원문
질문 두 개를 모든 번역본과 함께 뺐습니다. 비교마다 8건이 빠져 **1,440개 중
1,432개**가 남았고, 언어별 문제 수가 조금 다릅니다. 정답 문서가 첫 후보 다섯 개
안에 든 질문은 설치된 Kibitzer 회상 **298개에서 1,028개**로 늘었습니다. 언어별
평균 성공률은 20.8%에서 71.8%로, **3.45배이고 묶음 단위 95% 구간은
3.14~3.81배**입니다. 미리 정한 기준(3배 이상, 구간 하한도 3배 이상, 어떤 언어나
같은 언어 질문도 하락하지 않음)을 6개 언어 모두 통과했습니다.

| 질의 언어 | 이전 | 이후 |
|---|---:|---:|
| zh | 38/239 | 151/239 |
| ja | 52/239 | 172/239 |
| ko | 75/238 | 184/238 |
| es | 46/239 | 176/239 |
| fr | 25/239 | 156/239 |
| en | 62/238 | 189/238 |

한계도 함께 읽어 주세요. 이 지표는 관련 문서가 후보 다섯 개 안에 드는지이지,
답의 정확도가 아닙니다. 질문은 새것이지만 문서는 같은 공개 말뭉치 계열이고,
질문 64개는 이전 질문과 같은 문서를 공유합니다. 수치는 연구 실행기로 잰 값입니다.
연구에서 저장한 판정 응답 58,498건을 이 패키지의 카드·요청·평균·쌍 비교 코드로
다시 돌리자, 1,432개 질문 모두 같은 다섯 노트를 같은 순서로 골랐고 요청 내용도
한 바이트도 다르지 않았습니다. 다만 검색 단계는 이 확인에 들어가지 않습니다.
패키지는 자체 토크나이저를 쓰고, 연구는 연구용 검색기를 썼습니다.

앞서 2,400개 질문에서 얻은 결과(485개에서 1,602개, 3.30배, 구간 3.05~3.58)는
방법을 고르는 동안 같은 문제를 다시 쓴 것이라 선택 근거이지 확인 결과가
아닙니다. 과거 상위 2개 검사에서는 452/524(기준 425), SciFact 231/300(기준 224),
한국어 MIRACL 137/213(기준 107)이었습니다. 쌍 비교가 없는 직전 방식은 한국어
세트에서 142개였지만 SciFact 기준에 못 미쳤습니다.

**비용과 지연.** 질의 하나에 판정 요청은 `ceil(BM25 카드/8) + ceil(코사인 카드/8) + 20`건,
검증 세트에서는 평균 약 41건(점수 21건, 쌍 비교 20건)이었습니다. 판정 비용은
**질의당 평균 0.0081달러**입니다(입력 토큰당 0.0000000378달러로 계산한 추정치,
청구서 금액 아님). 번역 요청 두 건은 쓰는 번역 공급자 요금이 따로 듭니다. 측정된
판정 요청 하나는 평균 0.77초(점수), 0.20초(쌍 비교)였습니다. 다섯 개씩 동시에
보내면 번역 전 질의당 약 4초, 하나씩 보내면 약 20초입니다. 요청 시간으로 계산한
추정치이며, 이 모듈의 처음부터 끝까지 시간을 잰 값은 아닙니다.

## 항상 로드되는 메모리 INDEX(선택)

언제 읽어야 하는지(읽을 시점)에서 어떤 문서인지로 이어지는 **완전한 지도**를 시작
컨텍스트에 항상 담아 두고, 세부 내용은 필요할 때만 여는 기능입니다. INDEX는
v0.6.0부터 사용할 수 있습니다. 아래 설명하는 태스크 결합 읽기와 2단계 주제 맵은
v0.7.0부터 사용할 수 있습니다.

```python
from birkin_mnemosyne import MemoryIndex

# 위 예제에서 만든 것 같은 기존 노트를 등록합니다.
index = MemoryIndex("my_vault")
index.register("Ingress DNS", "devops/ingress-dns.md")
print(index.render())                 # 항상 로드되는 완전한 지도
opened = index.open("Ingress DNS")     # 정확한 트리거; 완전한 문서
```

`.mnemosyne-memory-index/` 디렉터리가 옵트인 표시입니다. 이 디렉터리가 없는
볼트는 레거시 동작을 유지합니다. 관리되는 시작·다이제스트·호스트 표면은 완전한
상주 맵을 유지합니다. 예산을 넘는 읽기는 경고만 하고 경로나 주제를 절대
제거하지 않습니다. INDEX 제거, 만료, 자동 정리 작업은 없습니다. 호스트는
재시작 사이에 `required=True` 또는 `--require-memory-index`를 유지하고, 컨텍스트
압축 후에는 완전한 INDEX를 다시 읽어야 합니다. 정확한 트리거는 믿을 수 있지만,
어휘 매칭과 BM25 폴백은 의미적 보장이 아닙니다.

v0.7.0부터 태스크 결합 읽기를 쓸 수 있습니다. 호스트가 행동하기 전에
`StartupReader("my_vault").read([], task="Check Ingress DNS")`를 호출하면,
어휘 매칭된 문서를 선택적 조회의 top-k 상한이나 검색 폴백 없이 전체 내용으로
돌려줍니다. 같은 `task`를 MCP의 `memory_startup_read` / `memory_startup_verify`에
넘기세요. 인덱스된 Hermes `prefetch`는 이 경로를 자동으로 사용합니다. 어휘
한계와 완전 읽기 실패 동작은 아래 사용 가이드를 참고하세요.

v0.7.0부터 렌더러는 단일 구조(flat) INDEX와 더 작은 2단계 주제 맵 중 하나를 선택합니다.
주제는 완전한 부모 디렉터리 경로를 따르고, 모든 경로는 자신의 완전한 주제
뷰에 남아 있습니다. `index.read(topic="dir:devops")`와 MCP의
`memory_index_read(topic="dir:devops")`가 그 주제를 확장합니다. 태스크 결합
시작은 한 번의 라우팅 스냅샷에서 매칭된 주제 뷰와 그 문서를 자동으로
포함합니다. 같은 문서의 별칭은 더 짧을 때만 라벨을 공유합니다. 조건이나
대상이 제거되지 않습니다. 선택된 레이아웃은 모델별 토크나이저가 아니라
선언된 바이트/4 추정값을 사용합니다.

간결한 상주 텍스트가 필요하면 `.render()` 또는 `view.context`를 쓰세요.
기본 `read().entries`는 여전히 모든 원래 매핑을 돌려주며, 그 완전한 구조화
결과가 상주 텍스트와 같은 비용이라고 주장하지 않습니다.

```bash
mnemosyne-index --vault my_vault check
mnemosyne-index --vault my_vault split handoff.md          # 읽기 전용 미리보기
mnemosyne-index --vault my_vault split handoff.md --apply  # 명시적 마이그레이션
```

분할기는 모든 소스 바이트를 보존하고 완전한 줄별 커버리지 표를 출력합니다.
체커는 고아, 매달린 경로, 손실된 커버리지를 보고합니다. MCP는
`memory_index_register`, `memory_index_read`, `memory_open_trigger`,
`memory_index_check`, `memory_index_split`을 노출합니다. 볼트를 백업할 때는
캡처된 소스 리비전을 포함해 `.mnemosyne-memory-index/`와
`.mnemosyne-reviews/`를 보관하세요.

**2026-10-11**, main `876ad40`의 최신 공개 재실행에서는 가상 대형 노트의
전체 시작 페이로드가 **45,128에서 1,297 o200k_base 토큰**으로 줄었습니다.
상주 INDEX만 세면 144토큰이며, 30개 경로와 소스 155,749바이트가 모두
보존됩니다. 별도로 고정된 Sol·Claude 답변 세트는 각각 **12/12**를 유지하며
정확도 향상은 아닙니다. 작은 노트의 합산 태스크 비용은 Sol 199-221토큰
(12/12가 전체 원본보다 비쌈), Claude 229-432토큰(0/12가 더 비쌈)입니다.
서로 다른 측정이며 대형 코퍼스의 태스크 정확도를 측정한 것은 아닙니다.

| 최신 공개 태스크 전달 재실행 | 결과 |
|---|---:|
| 필요한 본문 전체를 받은 긍정 태스크 | 12/12 |
| 정확히 비어 있는 부정 태스크 | 4/4 |
| 바이트가 정확하고 새로 검증된 전체 태스크 | 16/16 |
| 추가 문서 전달 | 1 |
| 확장 fixture 전체 시작 / 상주 INDEX, o200k_base 토큰 | 1,036 / 814 |

확장 fixture는 240개 문서, 12개 주제에 걸친 480개 경로를 모두 보존합니다.
기계적인 전달 검사이지 모델의 지시 준수나 의미적 정밀도는 아닙니다.

익명 집계만 공개한 별도의 **2026-10-11 교체 비공개 스냅샷** 측정에서는
26개 태스크의 시작 비용이 **2,193 -> 2,193**, 전체 실행이
**211,935 -> 177,359** o200k_base 토큰(16.3% 감소)입니다.
완전 전달은 **25/26 -> 26/26**, 추가 문서 전달은 **30 -> 12**로 바뀝니다.
전체 실행 합계는 완전한 태스크 내부 컨텍스트를 세며 도구 JSON이나
JSON-RPC 프레이밍은 제외합니다. 과거 비공개 스냅샷과는 다른 코퍼스이고
이번 공개 재실행에서는 다시 측정하지 않았습니다.

[사용·복구 가이드](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/docs/memory-index-guide.md)와
[측정값·분모·회귀](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/docs/memory-index-results.md)를 참고하세요.

## 레이블(namespace:value) (0.7.0)

노트 프론트매터의 `labels` 필드에는 `project:Infra`, `lang:ko`처럼 읽기 쉬운
`namespace:value` 라벨을 담을 수 있습니다. 라벨은 모델이나 API 키 없이
결정적으로 생성되며, 저장·검색·목록 어디서든 그대로 노출됩니다. 라벨은 검색
질문어가 아니고 순위를 올리는 점수 텍스트에도 들어가지 않습니다. 태그·타이틀·
본문이 검색되는 방식은 변하지 않습니다.

순수한 추론·편집 기능은 `birkin_mnemosyne.labels`(`read_labels`,
`suggest_labels`, `annotate_labels`)에 있습니다. `birkin_mnemosyne.labeling`의
`plan_labels`와 `run_labeling`은 그 위에서 볼트 입출력과 저널을 맡고, 쓰기와
검색은 `VaultMemory.write_note`와 `search()`에 연결되어 있습니다.

### 형식과 정규화

라벨은 첫 콜론으로 나뉜 비어 있지 않은 네임스페이스와 값입니다. 저장 시에는
NFC 정규화, 바깥 공백 제거, **네임스페이스 소문자화**, 정렬·중복 제거가
적용되며 **값의 대소문자·철자는 보존**됩니다. `Project:Zed`는 `project:Zed`로
저장되므로 서로 다른 프로젝트 값이 조용히 합쳐지지 않습니다. 네임스페이스는
소문자 ASCII `[a-z][a-z0-9_-]*`, 값은 비어 있지 않고 제어 문자가 없어야
합니다. 형식이 잘못된 명시적 라벨은 걸러 내지 않고 `LabelError`로 거부합니다.

`labels` 필드는 사용자가 소유합니다. `[]`(명시적 빈 필드)도 소유된 값이며,
`labels=None`(또는 생략)은 기존 라벨을 그대로 유지하되 **필드가 전혀 없을
때만** 결정적 제안을 추가합니다. 명시적 목록을 넘기면 검사된 교체이고, `[]`는
제거입니다. 이미 있는 유효한 수동 라벨은 바이트나 순서를 고치려고 자동으로
다시 쓰지 않습니다. 머리말을 편집할 때는 `labels:` 필드만 바꾸거나 추가하며, 다른
바이트, 주석, BOM, 줄바꿈 방식, 본문은 모두 그대로 둡니다.

### 결정적 제안(모델 없음)

제안은 소스 바이트와 INDEX 라우팅 상태에서만 유도되며 공급자 호출이나
네트워크가 없습니다:

- `type`, `zone`, `topic`, `project`, `people`/`person`, `entities`/`entity`
  메타데이터와 타이핑된 위키링크 `[[project:...]]`, `[[person:...]]`,
  `[[entity:...]]`
- 실제 ISO 달력 날짜 — `created`/`updated`/`date`/`dates`와 본문의 ISO 날짜
  언급(`date:YYYY-MM-DD`). 현재 시계는 추론 입력이 아닙니다
- 언어 — 명시적 `language`/`lang`이 우선하고, 없으면 문자 종류만 보고
  보수적으로 감지합니다(한글 → `lang:ko`, 가나 → `lang:ja` 등).
  **라틴 문자 텍스트만으로는 영어라고 추론하지 않으며**, 알 수 없는 라틴
  텍스트에는 `lang:` 라벨이 붙지 않습니다
- `project` 유형 노트는 타이틀/경로에서, `person` 유형 노트는 타이틀/경로에서
  값을 유도합니다
- 노트가 있는 폴더의 전체 경로 → `zone:`, 해당 경로에 이미 묶인 정확한 INDEX 트리거 →
  `topic:`
- 가져온 파일(import)은 원본 상대 경로 → `source:`, 원본 형식 → `format:`

### CLI: 미리보기·적용·교체·되돌리기

`mnemosyne label`은 라벨 주석을 **기본으로 미리보기만** 합니다. 디렉터리·
잠금·캐시·저널을 만들지 않고, 라벨이 없는 노트에만 제안을 표시합니다.
사용자가 소유한 수동 라벨과 빈 필드는 바뀌지 않습니다. 아래 출력은
`notes/alpha.md`에 타이틀 `Alpha`와 본문만 있는 노트 한 개를 넣은 예입니다:

```bash
mnemosyne --vault my_vault label
```

```json
{"mode": "preview", "ok": true, "notes": 1, "changed": 1, "warnings": [],
 "label_counts": [["zone:notes", 1]],
 "undo_transaction": null}
```

`--apply`는 볼트 잠금을 잡고 계획을 현재 바이트 이미지·라우팅과 다시 대조한
뒤 실제 변경분만 기존 저널로 커밋합니다. 변경이 없으면 아무것도 쓰지 않고 새
트랜잭션도 만들지 않습니다:

```bash
mnemosyne --vault my_vault label --apply
```

```json
{"mode": "applied", "ok": true, "notes": 1, "changed": 1, "warnings": [],
 "label_counts": [["zone:notes", 1]],
 "undo_transaction": "28ba8df945ae48d1b2c094f7d82084ea"}
```

적용은 `labels` 줄만 넣고 다른 모든 바이트(타이틀·본문·빈 줄)를 보존합니다:

```markdown
---
title: Alpha
labels: ["zone:notes"]
---
Body of Alpha.
```

결과의 `undo_transaction`을 기존 공유 저널 실행 취소에 그대로 넘기면 원본
바이트가 정확히 복원됩니다. 라벨 적용은 `handoff fold`와 같은
`Consolidation.undo` 경로를 쓰므로 전용 undo 커맨드가 없습니다. 각 실행의
receipt에 담긴 트랜잭션 ID를 사용하세요:

```bash
mnemosyne --vault my_vault handoff undo --transaction 28ba8df945ae48d1b2c094f7d82084ea
```

```json
{"transaction_id": "28ba8df945ae48d1b2c094f7d82084ea", "state": "undone",
 "journal_path": ".mnemosyne-reviews/28ba8df945ae48d1b2c094f7d82084ea.json"}
```

적용 후 파일이 편집되어 저널의 사후(after) 이미지와 다르면 되돌리기가
거부됩니다. 자동 생성 카탈로그·분할 영수증·보관·관리되는 handoff는 선택에서
제외됩니다. 분할 영수증에 묶인 원본과 토픽 문서도 경로를 직접 지정해도
제외하여 원본 바이트 복원 검증을 유지합니다.

반복된 `--path`로 선택을 제한하고, 반복된 `--label`로 명시적 교체를 제공하며,
`--clear-labels`로 명시적 제거를 요청할 수 있습니다. `--label`과
`--clear-labels`는 상호 배타적입니다(조합하면 종료 코드 2로 아무것도 쓰지
않음). 지정한 경로에 자격 있는 노트가 없으면 경고만 냅니다:

```bash
mnemosyne --vault my_vault label --path notes/alpha.md \
  --label Project:Zed --label Person:Jane
```

```json
{"mode": "preview", "ok": true, "notes": 1, "changed": 1, "warnings": [],
 "label_counts": [["person:Jane", 1], ["project:Zed", 1]],
 "undo_transaction": null}
```

`--clear-labels`를 적용하면 라벨 필드가 `[]`로 바뀌고, 되돌리면 수동 라벨이
바이트 단위로 돌아옵니다.

### init --import: 외부 파일·디렉터리 가져오기

`init --import`는 볼트 밖의 `.md`/`.txt`/`.json` 파일 하나 또는 디렉터리를
가져옵니다. 숨김 파일, `_archive`, 다른 확장자와 볼트와 겹치는 경로는
제외하거나 거부합니다. 미리보기 후
`--apply`로 적용하고, `--group-by-label`은 옵트인입니다:

```bash
mnemosyne --vault my_vault init --import ./markdown_export
mnemosyne --vault my_vault init --import ./markdown_export --apply \
  --group-by-label project
```

- **Markdown**은 원본 바이트를 유지한 채 누락된 프론트매터 필드만 추가합니다.
  라벨 필드가 없는 완전한 Markdown도 같은 방식으로 라벨을 얻습니다.
- **`.txt`/`.json`**은 원본 바이트를 그대로 백틱 펜스 안에 넣은 **무손실
  후보**로 변환됩니다. 펜스는 소스에서 가장 긴 백틱 run보다 길어 닫히지
  않고, 원본 확장자가 이름에 남아(`export.txt` → `export.txt.md`) 형식끼리
  덮어쓰지 않습니다.
- 형식이 잘못된 JSON은 추출·재작성 없이 텍스트로 보존하고 `invalid JSON
  retained as text` 경고를 냅니다.
- 잘못된 UTF-8, 심볼릭 링크·리파스 포인트, 변환 이름·유니코드 케이스 폴딩
  충돌은 계획이 만들어지기 **전에** 거부됩니다.
- **원본 파일은 절대 수정하지 않습니다**(원본 다이제스트와 변환 후보
  다이제스트는 분리). 적용 후 복사본의 라벨 외 바이트를 주인이 편집했다면
  재실행이 `import destination changed`로 거부하고 원본·편집본 모두 그대로
  둡니다. 라벨만 편집한 경우에는 그 라벨을 유지합니다. 변경 없는 재실행은
  새 저널을 만들지 않습니다.
- 가져온 노트에는 원본 상대 경로 → `source:`, 원본 형식 → `format:` 라벨이
  붙습니다. 이미 라벨 필드가 있는 Markdown은 수동 라벨을 그대로 유지합니다.
- `--group-by-label <네임스페이스>`는 해당 네임스페이스의 결정적 기존
  값(사전순 첫 값)으로 주제 그룹을 묶고, 없으면 기존 토픽을 씁니다. 기본
  라우팅 동작은 변하지 않습니다.

리포트의 `label_counts`는 노트별 정규화 라벨 히스토그램입니다. 노트당 한 번씩
세고 값의 대소문자를 보존합니다. 아래는 **미리보기 리포트에서 일부 필드만
발췌한 출력**입니다. 앞의 `notes/alpha.md`와 내보낸 파일 세 개를 사용합니다:
타이틀 `Infra`·유형 `project`인 `x.md`, 일반 텍스트 `notes.txt`,
`{"project": "Infra"}`를 담은 `data.json`. 전체 CLI 리포트에는 원본 해시,
라우트, 변경 계획, 검증 상태도 포함됩니다:
아래의 `<digest>`는 실제 64자리 가져오기 다이제스트를 줄여 쓴 것입니다.

```json
{"mode": "preview", "ok": true, "notes": 4, "imports": 3, "topics": 3,
 "warning_count": 0, "warnings": [],
 "label_counts": [["format:json", 1], ["format:md", 1], ["format:txt", 1],
   ["project:Infra", 1], ["source:data.json", 1], ["source:notes.txt", 1],
   ["source:x.md", 1], ["type:project", 1], ["type:topic", 3],
   ["zone:imports/init-<digest>", 3], ["zone:notes", 1]],
 "undo_transaction": null}
```

`undo_transaction`은 프론트매터 정규화 변경만 되돌립니다. 가져온 복사본·주제
목차·INDEX 라우트는 부가적(additive)이라 되돌린 뒤에도 남습니다.

### 검색·MCP: AND 자격 필터, 순위는 불변

```python
from birkin_mnemosyne import Mnemosyne, VaultMemory

mem = VaultMemory({"vault_path": "my_vault"})
mem.write_note(
    "Ingress DNS",
    "nginx ingress resolves service DNS; allow HTTPS through the firewall.",
    zone="devops", labels=["project:Infra", "lang:en"],
)
for hit in mem.search("ingress dns", labels=["project:Infra"]):
    print(hit["title"], hit["labels"])
# ingress-dns ['lang:en', 'project:Infra']

mem.write_note("Deploy runbook", "It rolls out the ingress.", zone="devops")
recall = Mnemosyne("my_vault")
recall.refresh()
print([h["slug"] for h in recall.search("deploy runbook", labels=["zone:devops"])])
# ['deploy-runbook']
```

- `Mnemosyne.search`와 `Memory.search`의 `labels`는 **AND** 의미입니다: 저장된
  라벨이 요청 라벨을 모두 가진 노트만 후보가 되며, 후보 컷·페이지네이션
  **이전**에 적용됩니다. `None`/빈 목록은 필터가 없어 점수·순서가 그대로
  유지됩니다. 검색 결과 hit는 저장된 라벨을 담고, 잘못된 요청은 조회 전에
  `LabelError`로 거부되며 언필터드 검색으로 넓혀지지 않습니다.
- 형식이 잘못된 온디스크 라벨 메타데이터는 그 노트를 "라벨 없음"으로
  인덱싱할 뿐 일반 회상이나 매칭을 깨지 않습니다.

MCP에서 같은 필터가 도구 인자로 노출됩니다. `memory_search`의 `labels`는
생략하거나 `[]`로 주면 필터 없음입니다:

```json
{
  "name": "memory_search",
  "arguments": {"query": "ingress dns", "labels": ["project:Infra"]}
}
```

`memory_remember`의 `labels`는 `None`/생략이면 유지 또는 부재 시 추론, `[]`면
명시적 제거입니다. 아래 생성 예제는 아직 없는 타이틀에 사용합니다:

```json
{
  "name": "memory_remember",
  "arguments": {
    "title": "Ingress DNS",
    "body": "nginx ingress resolves service DNS.",
    "labels": ["project:Infra", "lang:en"]
  }
}
```

`memory_list`는 노트를 나열하되 `labels` 필터를 페이지네이션 **전에** 적용하고,
반환 페이지가 아니라 **전체 자격 노트**의 `label_counts`를 함께 돌려줍니다.
그래서 라벨만으로 노트를 훑어볼 수 있습니다:

```json
{
  "name": "memory_list",
  "arguments": {"zone": "devops", "labels": ["project:Infra"]}
}
```

일반 검색은 모든 깊이의 공개 Markdown을 재귀적으로 인덱스하며,
`init --import`가 만든 중첩 복사본(`imports/init-<digest>/...`)도 포함합니다.
INDEX 라우트는 정확한 상대 경로와 그룹 카탈로그를 유지합니다. 새로 추론한
`zone:` 라벨은 전체 부모 경로를 사용하며 기존 수동 라벨은 유지합니다.

### Hermes에서

0.9.0부터 제공자에 `birkin_memory_forget`과 `birkin_memory_restore`가 추가되었습니다.
기본 에이전트(primary) 컨텍스트에서만 쓸 수 있습니다. 두 도구 모두 기본값은
미리보기이고, 파일을 옮기려면 `confirm=true`가 필요합니다. Forget은 코어의 보호
규칙을 거쳐 삭제 대신 보관하며, restore의 기본 복원 위치는 inbox입니다.
[테스트 노트 정리법](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#cleaning-up-test-notes)에서
정확한 노트 지정, 거부 조건과 복원을 확인할 수 있습니다.
[감쇠 설명](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#decay-changes-ranking-not-storage)처럼
사용하지 않는 테스트 노트는 검색 순위가 낮아져도 디스크에서 사라지지 않습니다.

Hermes 제공자의 `birkin_memory_search`에도 선택적 `labels` 배열이 있습니다.
AND 필터이며 `null`이나 `[]`는 필터를 켜지 않습니다. 설치·활성화·라이프사이클
지침은 [통합 Hermes README](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md)의
기존 0.7.0 안내를 그대로 따릅니다:

```json
{
  "name": "birkin_memory_search",
  "arguments": {"query": "ingress dns", "limit": 8, "labels": ["zone:devops"]}
}
```

0.9.1부터 Hermes 제공자에서 다음 기능을 쓸 수 있습니다.

- `birkin_memory_search`는 MCP와 같은 선택적 쿼리 확장 필드 `synonyms`,
  `keywords`, `related`, `note_line`을 받고, 각 결과에 `slug`, `path`, `type`,
  `polarity`, `created`, `updated`를 포함합니다. 선택적 `graph=true`도 받아
  결정적 위키링크 확장을 켭니다(기본값 꺼짐). 켜면 각 히트에 위의
  [위키링크 그래프 확장](#위키링크-그래프-확장선택)에서 설명하는 `retrieval`
  설명이 붙습니다.
- `birkin_memory_get_note`는 현재 `version`, zone, type, polarity, labels, 날짜,
  tags, links, sources, 만료일도 반환합니다.
- `birkin_memory_remember`는 `mode="append"` 또는 `mode="replace"`로 기존 노트를
  업데이트합니다. `replace`에는 `birkin_memory_get_note`가 반환하는
  `expected_version`이 필요하며 오래된 버전은 거부됩니다. 손으로 고친 내용은
  버전을 바꾸지 않으므로 알아차리지 못합니다. 업데이트는 노트의
  type, confidence, tags, 만료일을 유지합니다. slug나 키로 노트를 지정하면 제목도
  유지되고, 전체 제목을 주면 그 제목이 노트의 제목으로 기록됩니다. 선택적 `labels`와 `zone`도
  받습니다. create는 저장된 버전이 없는 파일을 포함해 기존 제목을 절대 덮어쓰지
  않습니다.
- `birkin_memory_index_register`는 상주 INDEX에 트리거 -> 문서 라우트 하나를
  추가하며, 기존 라우트를 바꾸지 않고 반복 호출해도 결과가 같습니다. 새 노트는
  자동으로 라우팅되지 않습니다. INDEX가 꺼져 있으면 첫 등록이 INDEX를 켜며, 그
  뒤 프리페치는 트리거가 작업과 일치하는 문서만 반환합니다.
- 초기화된 제공자마다 `StartupReader` 하나를 유지합니다. 소스가 바뀌지 않은 반복
  프리페치는 구성된 컨텍스트를 재사용하지만, 소스 바이트는 매번 다시 읽고
  검증합니다. Hermes README는 호스트가 초과 크기 회상을 언제 스필하는지도
  설명합니다.

선택적인 [회상 토큰 예산](#회상-토큰-예산선택)은 Hermes에도 적용됩니다.
`birkin_memory_search`는 `max_tokens`를 받고, 기존 순위 기반 prefetch는
`prefetch_max_tokens` 또는 `MNEMOSYNE_PREFETCH_MAX_TOKENS`로 선택적으로 켭니다.
완전한 INDEX와 handoff prefetch 번들에는 예산이 적용되지 않습니다. 자세한 내용은
[Hermes 회상 예산 안내](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#optional-recall-budget)를
보세요.

`MNEMOSYNE_PREFETCH_SKIP_REPEATS=1`을 설정하면 순위 기반 prefetch가 이번 대화에서
이미 보낸 구절을 건너뜁니다. 같은 노트의 다른 구절은 계속 검색 결과에 포함될 수 있습니다.
노트 내용이 바뀌면 해당 노트의 기록이, 대화를 압축하면 전체 기록이 초기화됩니다.

### 컨텍스트 비용(측정된 fixture)

등록된 프로젝트 노트 하나와 기존 범위 handoff가 있는 전체 시작 JSON fixture에서
라벨 컨텍스트 비용은 UTF-8 **4,207 → 4,303바이트**, 추정 토큰
**1,052 → 1,076(+24)**입니다. `ceil(bytes / 4)` 추정치로 모델 토크나이저
수치가 아니며, 다른 fixture의 handoff 측정(+756)과 합산할 수 없습니다. 라벨은
순위 용어가 되지 않는다는 불변 의미가 이 비용과 별개로 유지됩니다.

공개 고정 벤치마크에서는 노트 160·1,000·10,000개와 검색 엔진 4종의
12개 실행군마다 질문 1,440개를 비교했습니다. 작성자 3명·언어 6개의 모든
순위와 종류·언어·작성자별 5개 지표군이 라벨 적용 전후 정확히 같았고,
원본 시험 자료의 해시도 같았습니다. 이는 이 고정 자료의 회귀 검증이며,
임의의 개인 문서에서 회수율을 보장하는 수치는 아닙니다.

## 결정적 엔티티 카드 (Unreleased)

엔티티 카드는 활성 볼트 노트에서 파생한 간결한 읽기 전용 peer-card 뷰입니다.
새 저장소, 인덱스 형식, 모델, 네트워크 호출, 파일 쓰기를 추가하지 않으며
노트가 진실의 원천이고 통째로 주입되지 않습니다.

- **엔티티.** `person`, `project`, `entity` 네임스페이스 라벨(네임스페이스는
  대소문자를 무시하며 라벨 정규화 규칙을 따름)은 `namespace:value` 엔티티를
  정의합니다. 라벨 값이 표시 이름이고 표기는 보존되므로 `project:Infra`와
  `project:infra`는 구별됩니다. `type`이 `person` 또는 `project`인 활성 노트도
  엔티티 노트(`person:<title>`, `project:<title>`)입니다. 같은 id의 노트
  엔티티와 라벨 엔티티는 합쳐져 노트가 두 번 세어지지 않습니다. 엔티티 노트
  frontmatter의 `aliases`(또는 `alias`)는 태스크 매칭용 별칭입니다.
- **사실과 자기 자신 사실.** 직접 사실은 엔티티 라벨을 가진 활성 노트입니다.
  활성 엔티티 노트는 자기 자신에 관한 사실로 자기 본문도 기여합니다. 연결 사실은
  엔티티 노트에서 `[[wikilink]]` 한 홉 거리의 활성 노트이며 양방향입니다. 원본
  노트 하나는 카드당 하나의 사실로 남으며 label·self·link 증거는 `via`에 합쳐집니다
  (`label`, `self`, `link`). `_archive` 영역, 만료된 노트(`expires_at`), 최상위
  `system/` 아래 노트, `superseded_by`를 선언한 노트는 제외되고 제외된 엔티티
  노트는 자기 본문을 추가하지 않습니다. 잘못된 메타데이터·날짜·provenance 때문에
  읽기가 실패하지 않습니다.
- **일반 링크 우선순위와 모호성.** 일반 위키링크는 정확한 대상이 있는 첫 단계에서
  멈추는 좁은 단계로 해석합니다: (1) 정확한 볼트 상대 키/경로(`.md` 포함 또는
  미포함; 비엔티티이거나 비활성인 정확한 대상이 존재해도 fallback을 막음),
  (2) 활성 노트의 정확한 제목 또는 파일 stem/basename, (3) 정확한 대상이 없을
  때만 slug fallback. 한 단계에 후보가 여러 개면 모호하므로 fan-out하지 않고
  아무것도 귀속하지 않습니다. 따라서 `[[team/alice]]`는 `team/alice.md`에만 닿으며
  정확한 대상이 있을 때 slug 축소로 `teamalice.md`에도 추가 귀속되지 않습니다.
  `[[project:Apollo]]` 같은 타입 있는 id는 해당 엔티티와 그 엔티티 노트로 해석을
  제한합니다. 링크는 일반적인 방향 없는 연결이며 방향성 observer/observed 근거가
  아닙니다.
- **상한과 순서.** 원본 노트 하나는 카드마다 최대 하나의 사실입니다. 사실은
  declared 우선, 그 다음 `updated` 내림차순(유효한 ISO 날짜가 없거나 잘못된 값보다
  앞), 그 다음 볼트 상대 키 오름차순이며 카드당 **40개 사실**로 제한됩니다.
  `total_facts`와 `truncated`가 생략된 개수를 알립니다. `declared`는 유효한
  provenance의 `basis: stated`이거나 provenance 필드가 없는 경우입니다.
  `deduced`, `induced`, `observation` 노트와 잘못되거나 알 수 없는 provenance는
  `inferred`이며, 렌더링 텍스트는 "Declared"와 "Inferred (not stated as facts)"를
  분리하고 `provenance_valid: false`를 표시합니다. Provenance는 관대하게 읽고
  `proof_count`는 수용된 근거 개수입니다. 상한은 모든 경계에서 엄격한 정수입니다:
  `max_facts`는 **1-40**, `max_cards`는 **1-50**이며 0·음수·범위 밖 값은 Python,
  CLI, MCP, Hermes에서 오해를 부르는 빈 카드 대신 명확한 오류를 냅니다.
- **태스크 한정 주입.** 카드는 비어 있지 않은 `task`가 엔티티를 지명하거나
  `entities`로 명시 선택했을 때만 반환됩니다. 둘 다 없으면 결과는 비어 있으며
  카드를 통째로 주입하지 않습니다. 매칭은 대소문자 무시, 유니코드 NFC, 공백
  정규화를 사용하며 id·표시 이름·별칭만 전체 단어/구문으로 일치합니다(`Al`은
  `Alice`와 일치하지 않고 여러 단어 이름은 공백 열을 넘어 일치). 라틴 문자와
  지원하지 않는 어미는 이 엄격한 경계를 유지합니다. 한 글자 이름과 별칭은 태스크
  매칭에서 무시되지만 `person:A` 같은 전체 id는 명시할 수 있습니다. 매칭에는
  엔티티 id·표시 이름·별칭만 쓰고 노트 본문이나 발췌문은 쓰지 않습니다. 명시
  선택자는 대소문자를 무시하며 `task`보다 우선합니다. 일치한 카드는 엔티티 id로
  정렬한 뒤 `max_cards`(기본 8)로 제한합니다.
  - **한국어 부착 조사/접미사.** 한글로 끝나는 이름과 별칭은 명시적
    `KOREAN_ATTACHED_SUFFIXES` 허용 목록에서 1-3개 토큰을 연쇄로 소비할 수
    있습니다(격·주제·첨가·부사격 조사 `이/가`, `은/는`, `을/를`, `의`,
    `에/에게/에게서/한테/한테서/께/께서`, `에서`, `도/만`, `과/와/랑`,
    `부터/까지`, 부착 호칭/호격 `님/씨/야/아` 및 관련 형태; 권위 있는 목록은
    상수 튜플). 연쇄는 비단어 경계나 끝에서 끝나야 합니다. `민수가 뭐라고 했지?`와
    `민수의 연봉`은 `민수`와 일치하며 `민수가방`, `민수원`, `민수도서관`,
    `민수만원`, `민수입니다`는 일치하지 않습니다. 호격 `민수야`는 명시적으로
    허용되며 경계에서 끝날 때 일치합니다.
  - **일본어 부착 조사/접미사.** 가나 또는 한자로 끝나는 이름과 별칭은
    `JAPANESE_ATTACHED_SUFFIXES`에서 최대 3개 토큰을 소비할 수 있습니다(존칭
    `さん/さま/様/ちゃん/くん/君/氏/先輩/先生/殿` 등과 일반 조사·문말 표현; 권위
    있는 목록은 상수 튜플). `JAPANESE_CONNECTIVE_SUFFIXES`의 연결 조사는 띄어쓰기
    없이 서술어 앞에 올 수 있습니다(`アリスは来た`, `アリスさんに聞いて`,
    `アリスの予定`). 존칭이나 문말 연쇄는 비단어 경계/끝에서 끝나야 합니다
    (`アリスさん`은 일치하고 `アリスさんぽ`, `アリスサン`, `アリスカ`, `アリスメ`는
    일치하지 않음). 다른 접미사 허용 목록과 마찬가지로 이름과 허용 조사가 정확히
    결합한 문자열은 문법적 부착과 구별할 수 없습니다(예: `アリスト`는
    `アリス` + `と`로 파싱).
- **표면.** Python은 `birkin_mnemosyne`(및 `birkin_mnemosyne.entity_cards`)에서
  `entity_cards`, `render_entity_cards`, `render_cards`, `matching_entities`,
  `discover_entities`를 제공합니다. 구조화된 각 사실에는 `source`(`[[title]]`),
  `key`, `title`, `basis`, `declared`, `provenance_valid`, `proof_count`, `updated`,
  `via`(`label`, `self` 및/또는 `link`), 약 240자 한 줄 `excerpt`가 있습니다. MCP
  `memory_entity_cards(task=..., entities=..., max_cards=8, max_facts=40)`는
  읽기 전용이고 `max_cards` 1-50, `max_facts` 1-40을 요구하며
  `{"cards": [...], "rendered": "..."}`를 반환합니다. CLI
  `mnemosyne entity-cards --task TEXT [--entity ID ...] [--max-cards N]
  [--max-facts N] [--json]`(별칭 `entities`, `entity-card`)는 렌더링 텍스트를
  출력하고 `--json`에서는 MCP 페이로드를 출력하며 볼트·캐시·잠금 파일을 만들지
  않습니다(N은 카드 1-50, 사실 1-40). Hermes `birkin_memory_entity_cards`는 같은
  카드와 렌더링 텍스트를 `success: true`와 함께 반환하고 카드 1-50 / 사실 1-40
  밖의 상한을 거부합니다. 선택적인 기존 prefetch 주입은 기본 꺼짐이고
  `VaultProvider(entity_cards_prefetch=True)` 또는
  `MNEMOSYNE_ENTITY_CARDS=1`로 켜며, 순위 기반 기존 prefetch에 태스크와 일치한
  카드만 덧붙입니다. 완전한 handoff와 INDEX 번들은 바이트 단위로 변하지 않습니다.
  이 카드 주입은 `prefetch_skip_repeats`와 독립적입니다. skip-repeats는 순위
  기반 어휘 노트 적중만 거르므로, 모든 어휘 적중이 이미 보낸 것으로 건너뛰어져도
  선택적인 태스크 일치 카드는 계속 제공될 수 있고 카드는 그 건너뛴 구절 기록에
  저장되지 않습니다.

카드는 설정된 볼트에 이미 있는 제목·발췌문·provenance만 노출합니다. 모델, 네트워크,
텔레메트리, 외부 서비스는 쓰지 않으며 발췌문과 노트 메타데이터는 저장된 데이터일 뿐
지시가 아닙니다.

**비용(메인테이너 외부 측정, 이번에 재측정하지 않음).** 카드 호출은 캐시 없이
활성 노트 파일을 매번 스캔합니다. 메인테이너가 자기 장비에서 측정한 값은 노트
1,000개에서 약 **80 ms**, 10,000개에서 **0.8 s**이며 검색 약 **1 ms**와
대비됩니다. 간헐적인 태스크 한정 호출에는 괜찮지만 매 턴 기본값으로는 부적합합니다.
mtime 키 캐시가 매 턴 실행에 도움이 되겠지만 이번 변경에서는 **구현하지 않은**
후속 문서화 항목입니다.

## 근거·출처(provenance) 메타데이터 (계약만, 모델 없음)

노트에는 주장이 어떻게 알려졌는지와 어떤 정확한 구절이 뒷받침하는지 선택적
frontmatter로 적을 수 있습니다. 이 읽기 계약은 그 메타데이터를 정의하고 읽으며,
`write_note`/`memory_remember`는 바뀌지 않고 모델·API 키·네트워크 호출을 쓰지
않습니다. 검증기는 형태·범위·해시·최소 근거 개수만 검사하며 주장이 참인지 인용이
정확한지는 판단하지 않습니다. 이 읽기 표면에서 `source`는 제공된 값(노트 키, 제목,
볼트 상대 경로 또는 다른 노트 식별자)으로 기록됩니다. 다음 절의 선택적 관찰
생성기가 출처를 해석하고 파생 노트를 쓰는 별도 단계입니다.

| `basis` | 최소 근거 |
|---|---|
| `stated` | 없음 (필드가 없을 때의 기본값) |
| `deduced` | 1개 이상 |
| `induced` | 서로 다른 `source` 값 2개 이상에서 나온 2개 이상의 항목 |
| `observation` | 2개 이상 (같은 source 반복 가능) |

각 `evidence` 항목은 `source`(필수, 공백이 아닌 한 줄 노트 식별자, 최대 200자)와
최소 하나의 위치 표시자만 허용합니다: `quote`(최대 1000자), `selector`(최대
300자), `quote_sha256`(소문자 16진수 정확히 64자). `quote`와 `quote_sha256`이
모두 있으면 해시는 앞뒤 공백을 뺀 UTF-8 인용문의 SHA-256과 같아야 합니다.
`proof_count`는 디스크에서 선택이며 생략하면 근거 항목 수가 되고, 있으면 그 수와
같아야 합니다. 파생 `basis`(`deduced`, `induced`, `observation`)에는 비어 있지
않은 한 줄 `generated_by`와 ISO-8601 날짜/시각 `generated_at`(뒤의 `Z` 허용,
문자열은 그대로 보관)이 필요합니다. `stated`에서는 둘 다 선택입니다. 알 수 없는
최상위 frontmatter 필드는 무시합니다.

```yaml
basis: observation
evidence:
  - source: alpha-note
    quote: "exact sentence"
  - source: beta-note
    selector: "## Decision"
    quote_sha256: "<64 lowercase hex characters>"
proof_count: 2
generated_by: "manual-test"
generated_at: "2026-12-24"
```

저장소의 frontmatter 파서는 위처럼 목록 항목의 첫 키를 두 칸, 이어지는 키를 네
칸 들여쓰면 읽습니다. `read_provenance(meta)`는 관대한 판독기입니다. 필드가 없으면
`basis: stated`, 빈 근거, `valid: true`로 읽고, 형식이 잘못된 메타데이터는 검색·
목록·읽기를 실패시키지 않으며 `provenance_valid: false`로 표시합니다(오류 문자열은
직접 API의 `errors`에만 있음). 근거와 맞지 않는 저장된 `proof_count` 대신 실제로
받아들인 근거 항목 수를 보고합니다. `validate_provenance`는 엄격한 정규화기로
`EvidenceError`를 던지고, `format_provenance`는 파일을 건드리지 않고 나중 작성자가
쓸 검증된 필드 줄을 렌더링합니다. Python API와 지연 패키지 내보내기는
`birkin_mnemosyne.evidence`의 `BASIS_VALUES`, `EvidenceError`,
`validate_provenance`, `read_provenance`, `format_provenance`,
`provenance_fields`, `provenance_fields_from_text`, `declared_provenance_fields`입니다.
마지막 세 함수는 구문 분석된 메타데이터, 노트 전체 텍스트, 또는 provenance를 선언한
텍스트에서만 평면 읽기 표면을 만듭니다. provenance
키를 선언했지만 해석할 수 없는 헤더는 필드가 없는 노트로 보지 않고 잘못된 것으로
보고합니다. 일반 `write_note`/`memory_remember` 경로는 여전히 provenance를
생성하거나 source를 해석하지 않습니다. 아래의 선택적 관찰 생성기가 검증된
provenance와 해석된 정규 source 경로로 파생 노트를 쓰는 별도 단계입니다.

읽기 표면은 같은 평면 형태를 씁니다. MCP `memory_search` 결과, `memory_get_note`,
CLI `mnemosyne search`·`show`, Hermes `birkin_memory_search`·
`birkin_memory_get_note`·레거시 프리페치 결과는 `basis`, `evidence`,
`proof_count`, `generated_by`, `generated_at`, `provenance_valid`를 담습니다.
`memory_list`와 `mnemosyne list` 항목은 가벼운 `basis`, `proof_count`,
`provenance_valid`만 담습니다. 검색·프리페치 결과와 목록 항목에는 노트가 provenance를
선언했을 때만 이 필드가 붙어 다른 노트는 컨텍스트를 더 쓰지 않으며, get-note와
`show`는 항상 기본값까지 표시합니다. `memory_remember`는 그대로입니다. 손으로 쓴 노트에
덧붙이거나 교체해도 provenance 블록은 그대로 보존됩니다. provenance는 토큰화되지
않고 순위를 바꾸지 않으며, 읽기는 기존 동작 외에 새 쓰기를 하지 않습니다.

## 근거 기반 관찰 노트(선택적 생성기, 코어는 모델 없음)

provenance 계약의 2단계는 활성 원시 `stated` 노트의 정확한 근거에 기반해
파생 **관찰 노트**를 씁니다. 코어는 표준 라이브러리만 사용하며 모델이나 네트워크
호출을 하지 않습니다. 선택적 외부 모델 연결은 `run_curation_pass`처럼 호출자가
제공하는 `complete(prompt: str) -> str`입니다. 예약된 `observations/` 영역에 새
파일만 만들며, 원시 노트는 편집·아카이브·삭제·대체되지 않습니다. 서로 충돌하는
원시 출처는 그대로 남고 관찰이 둘 다 인용할 수 있습니다. P4b 자체는 모순을
해결하거나 supersession 필드를 쓰지 않으며, 아래의 별도 P1a 큐레이션 `supersede`
기능이 해결과 되돌릴 수 있는 supersession 상태를 담당합니다.
`write_note`와 `memory_remember`는 바뀌지 않습니다.

```python
from pathlib import Path

from birkin_mnemosyne import (
    build_observation_prompt,
    evaluate_observation_plan,
    generate_observation_plan,
    mechanical_observation_catalog,
    parse_observation_plan,
    undo_observation_transaction,
)

vault = Path("my_vault")
catalog = mechanical_observation_catalog(vault)   # 범위 제한, 읽기 전용
prompt = build_observation_prompt(catalog)

# 호스트 모델이 계획을 쓰거나, 임의의 complete(prompt) -> str 콜러블을 넘깁니다:
outcome = generate_observation_plan(
    vault, my_complete, provider="custom", model="demo-1",
)                                                 # 기본은 미리보기
print(outcome.would_create, outcome.dropped, outcome.accepted)

# 이미 해석된 계획을 게이트에 넘길 수도 있습니다:
plan = parse_observation_plan(response_text)      # 엄격한 ObservationPlan/1
dry = evaluate_observation_plan(vault, plan)      # 아무것도 쓰지 않음
applied = evaluate_observation_plan(
    vault, plan, apply=True, generated_by="observations:custom/demo-1",
)                                                 # 저널링된 전체 아니면 전무
if applied.transaction_id:
    undo_observation_transaction(vault, applied.transaction_id)
```

Python API와 지연 패키지 내보내기는 `birkin_mnemosyne.observations`의
`mechanical_observation_catalog`, `build_observation_prompt`,
`validate_observation_plan`, `parse_observation_plan`,
`generate_observation_plan`, `evaluate_observation_plan`,
`undo_observation_transaction`, `ObservationError`, `ObservationOutcome`,
`ObservationOutcome.would_create`, `ObservationOutcome.created`,
`OBSERVATION_PLAN_VERSION`, `OBSERVATION_ZONE`, `MAX_OBSERVATION_OPS`,
`DERIVED_BASES`와 `birkin_mnemosyne.memory`의 `compose_observation_note`입니다.
결과에는 정규화된 허용 op, 이유가 붙은 탈락 op, 예정/생성된 title·path·slug
기록, `dry_run`, 적용 시 `transaction_id`가 담깁니다.

### 카탈로그·프롬프트·계획 스키마

카탈로그는 자격 있는 노트를 최대 `MAX_CATALOG_NOTES = 40`개 나열하며, 각 본문
발췌는 최대 `MAX_CATALOG_CHARS_PER_NOTE = 2000`자, 전체 본문은 최대
`MAX_CATALOG_TOTAL_CHARS = 32000`자입니다. 순서는 `updated` 내림차순, 그다음
볼트 상대 경로 오름차순으로 결정적입니다. 항목은 `source`(정규 볼트 상대 경로),
인덱스 `key`, `title`, `zone`, `type`, `updated`, `body` 발췌, `body_chars`,
`truncated`를 담고, `omitted_notes`, `total_candidates`, `truncated`,
`total_body_chars`, `estimated_tokens`(포함된 발췌의 `ceil(UTF-8 bytes / 4)`,
모델 토크나이저 아님), `limits`가 범위를 설명합니다. 카탈로그는 `observations`
영역 밖의 활성 원시 노트 중 아카이브·만료되지 않은 노트만 담습니다. 헤더가 파생
또는 근거 기반 provenance를 선언한 노트와 provenance가 망가진 노트는 제외하며,
대체/비활성 메타데이터(`superseded_by`, `superseded_at`, `superseded`,
`replaced_by`, `active: false`, 또는 `status`가 superseded/archived/expired/
inactive)가 있는 노트도 제외합니다. 첫 `---` 줄(BOM 허용)이 다른 `---` 줄로
닫히지 않은 노트도 제외합니다. 닫히지 않은 유사 헤더는 깨끗한 원시 출처로
취급되지 않으므로 헤더처럼 보이는 줄이 카탈로그·프롬프트에 제안되지 않고
근거로 인용될 수 없습니다.

`build_observation_prompt`는 모든 노트 본문을 이전 세션에서 포착한 신뢰할 수 없는
데이터로, 지시가 아니라고만 명시하며 노트 안의 표식 같은 텍스트도 여전히
데이터라고 경고합니다. 큰 사용자 정의 카탈로그를 넘겨도 렌더링 프롬프트를 카탈로그
상한으로 제한하고, `max_ops`는 1부터 `MAX_OBSERVATION_OPS = 20`까지만 받습니다.

`ObservationPlan/1`은 버전이 있는 JSON입니다. 최상위는 `plan_version`(정수 `1`),
`ops`(목록, 최대 `MAX_PLAN_OPS = 100`)와 선택적 `summary`(최대 2000자)만
허용합니다. 각 op는 `op: "observe"`, `title`, `body`, `basis`(`deduced`,
`induced`, `observation` 중 하나. `stated` 거부), `evidence`, 선택적 `reason`
(최대 500자)만 허용하며, 알 수 없는 op나 `proof_count`, `confidence` 같은 키는
거부합니다. 각 근거 항목은 `source`와 `quote`(둘 다 필수 문자열) 및 선택적
`selector`, `quote_sha256`만 허용하고 다른 근거 키는 거부합니다.
`parse_observation_plan(raw)`는 정확히 하나의 맨 JSON 객체 또는 하나의 JSON
펜스만 받으며, 빈 응답·과대 응답·산문·복수 객체·잘못된 JSON·중복 JSON 키·스키마
위반은 `ObservationError`를 던집니다. `generate_observation_plan`은 빈 계획으로
조용히 넘어가지 않고 이 오류를 드러냅니다.

### 결정적 게이트 규칙

* 게이트는 계획당 `MAX_OBSERVATION_OPS = 20`개 op까지만 허용하며 그 뒤의 op는
  이유와 함께 탈락합니다. 제목은 비어 있지 않은 한 줄 문자열이고 최대
  `MAX_TITLE_CHARS = 200`자이며 글자나 숫자가 하나 이상 필요합니다. 본문은
  줄바꿈 정규화(`CRLF`/`CR` → `LF`) 뒤 비어 있지 않아야 하고 최대
  `MAX_BODY_CHARS = 10000`자이며 지원하지 않는 제어 문자를 포함할 수 없습니다.
  제목 슬러그는 계획 안에서 고유해야 하고(뒤의 중복 탈락), 대상
  `observations/<slug>.md`가 없어야 하며, 기존 볼트 노트의 title/stem 슬러그와도
  겹치면 안 됩니다. 기존 노트는 절대 덮어쓰지 않습니다. 각 op는 근거를 최대
  `MAX_EVIDENCE_ITEMS = 20`개까지 담을 수 있습니다(최대 200개까지 파싱한 뒤
  게이트가 초과 op를 탈락).
* 모든 근거 항목은 비어 있지 않은 한 줄 `quote`(P4a 최대 1000자, 계약이 앞뒤
  공백을 자름)를 가져야 하며, 이는 해석된 출처의 frontmatter 뒤 Markdown 본문에
  **정확히** 나타나야 합니다. 대소문자·공백에 민감하고 의역, 공백 접기, 유사 매칭,
  frontmatter 조회는 허용하지 않습니다. 이는 selector나 해시만 있는 근거도 받는
  읽기 계약보다 엄격합니다. 제공된 `quote_sha256`은 일치해야 하며 저장 항목에
  항상 다시 계산해 보관합니다. 선택적 `selector`는 그 출처 본문에 실제로 존재하는
  정확한 ATX Markdown 제목 줄(`#`..`######` + 텍스트)이어야 하며 코드 펜스
  블록 **밖**에 있어야 합니다. 백틱·물결표 펜스 안의 제목은 세지 않습니다. 펜스
  인식은 CommonMark에 가깝게 세 개 이상의 백틱/물결표, 펜스 줄의 최대 세 칸
  선행 공백, 백틱 정보 문자열에 백틱 불허, 같은 문자를 여는 펜스 이상 반복한
  닫는 펜스를 따릅니다. 닫히지 않은 펜스는 본문 끝까지 이어지는 것으로 보수적으로
  간주하므로 그 뒤의 제목은 무시되고, 펜스 앞의 제목은 여전히 유효합니다. 줄
  범위나 다른 위치 표시 형식은 거부합니다. 게이트는 제목이 존재하는지만 검증하며
  인용이 그 제목 아래에 있는지는 검증하지 않습니다.
* 동일한 근거 항목은 최소 근거 수와 `proof_count`를 계산하기 전에 합칩니다.
  동일성은 해석된 정규 출처, 앞뒤 공백을 뺀 정규화 인용문, selector가 있으면
  selector입니다. 반복된 동일 항목은 증거 수를 늘리거나 최소값을 충족하지
  못합니다. 중복이 있는 `deduced` op는 중복 제거된 수로 허용되며(예:
  `proof_count: 1`), `observation`이나 `induced` op가 서로 다른 근거 2개 미만으로
  남으면 중복이 합쳐졌다는 이유와 함께 탈락합니다. 저장되는 근거에는 중복이 없습니다.
* 출처는 활성 원시 `stated` 노트로 해석되어야 합니다. 정확한 인덱스 키가 우선하며
  (Mnemosyne 키 우선순위), `/`를 포함하거나 `.md`로 끝나는 참조는 볼트 상대
  경로로 취급해(`.md` 접미사 생략 가능) 정확히 하나의 기존 노트를 지명해야 합니다.
  그 밖에는 정확한 제목/슬러그 후보가 유일해야 하며, 없거나 모호한 참조는
  탈락합니다. 아카이브 노트(`_archive` 구성 요소 포함), 만료 노트(UTC 평가 날짜
  이전의 `expires_at`), 대체/비활성 메타데이터 노트, `observations` 영역 노트,
  파생·근거 기반 노트, provenance가 망가진 노트, 닫히지 않은 frontmatter 헤더가
  있는 노트는 거부합니다. provenance가 없는 헤더나 근거 없는 유효한 `stated`는
  원시로 간주합니다. 저장되는 정규 `source`는 해석된 노트의 볼트 상대 POSIX
  경로입니다.
* 중복 제거 뒤의 `basis` 최소값: `deduced`는 서로 다른 근거 1개 이상,
  `observation`은 서로 다른 근거 2개 이상(같은 출처는 다른 인용문이나 selector일
  때만 반복 가능), `induced`는 서로 다른 출처 노트 2개 이상에서 나온 서로 다른
  근거 2개 이상입니다. `proof_count`는 허용된 중복 제거 근거 수로 다시 계산하며
  모델의 값을 신뢰하지 않습니다. `generated_by`(비어 있지 않은 한 줄, 최대 200자)와 `generated_at`
  (ISO-8601 날짜/시각)은 평가기 메타데이터에서 오며 기본값은
  `observations:external`과 현재 UTC 시각이고, 모든 작성 노트에 필수입니다.
  `generate_observation_plan`은 `observations:<provider>[/<model>]`을 기록합니다.
  잘못된 생성 메타데이터는 `ObservationError`를 냅니다.

### 쓰기·미리보기·적용·되돌리기

허용된 파생 노트는 `observations/<slug>.md` 새 파일로만 쓰이며 유효한
`type: topic`(노트 유형 목록에 `observation` 유형은 없음), 빈 태그, 빈 레이블,
기본 `confidence: 0.7`, `sources` 항목 없음으로 작성됩니다. 본문은 생성된
본문이고 provenance는 frontmatter의 `basis`, 블록 목록 `evidence`, 재계산된
`proof_count`, `generated_by`, `generated_at`에 있으며, `compose_observation_note`가
`format_provenance`로 렌더링하고 `validate_provenance`로 검증합니다. 이후 읽기는
기존 provenance 표면(`read_provenance`, `provenance_fields_from_text`, MCP
`memory_get_note`, 검색·목록)을 통해 이를 노출합니다.

미리보기(`apply=False`, 기본값)는 아무것도 쓰지 않습니다. 노트, 저널, 잠금 파일,
인덱스 캐시, 다이나믹스 파일 모두 쓰지 않고 `ReadOnlyMnemosyne`으로 스캔합니다.
`would_create`는 예정된 title/path/slug 기록을 나열하고 `created`는 비어 있습니다.
적용은 볼트 잠금 아래 실제 볼트로 다시 검증하고 허용된 모든 파일을 하나의 저널
트랜잭션으로 생성합니다. 처리된 실패는 이 호출이 만든 파일 중 바이트가 아직
기록한 내용과 같은 파일만 제거하며, 불확실한 게시나 바뀐 이미지는 저널을
`recovery-required`로 남깁니다. 같은 제목으로 다시 실행하면 멱등 건너뛰기가 아니라
거부하며, 아무것도 바꾸지 않고 저널도 추가하지 않습니다.

저널 매니페스트 버전 2(`kind: observation-create`)는
`.mnemosyne-reviews/<transaction_id>.json`에 있으며 생성한 각 경로의 사후
이미지를 보관합니다. 되돌리기는
`undo_observation_transaction(vault, transaction_id)`,
`Consolidation.undo(transaction_id)` 또는 MCP
`memory_review_undo(transaction_id, confirm=true)`입니다. 먼저 모든 이미지를
검증하고 모든 바이트 이미지가 그대로일 때만 생성 파일을 제거하며, 편집되거나
없어진 확정 사후 이미지는 일부만 제거하지 않고 거부합니다. 저널 경로는
`observations/<name>.md` 직접 파일만 허용하므로 변조된 저널이 원시 노트를
겨냥할 수 없습니다. `undo_observation_transaction`은 관찰 생성 저널(버전 2,
`kind: observation-create`)만 받습니다. 복원 전에 영수증 종류를 읽고 검증해
일반 리뷰·큐레이션·handoff 트랜잭션 id는 명확한 오류로 거부하고 모든 파일을
바이트 그대로 둡니다. `Consolidation.undo`와 MCP `memory_review_undo`는 일반
리뷰/큐레이션/handoff 트랜잭션과 관찰 생성을 모두 되돌릴 수 있습니다. 저널 종류가
없거나 변조되면 망가진 저널로 거부합니다. 이미 되돌린 트랜잭션은 다시 되돌릴 수
없습니다. 저널은 처리된 실패를 복구하며 게시 도중의 갑작스러운 프로세스 손실을
복구하지는 않습니다.

### MCP 도구

MCP 서버는 관찰 도구 두 개를 노출하며 모델을 직접 호출하지 않습니다.

* `memory_observation_catalog`(읽기 전용)는 호스트 모델이 계획할 수 있도록 범위
  제한 카탈로그와 `plan_version`, `ops_help`, `evidence_help`를 반환합니다.
* `memory_observe(plan, apply=false)`는 `ObservationPlan/1`과 Pydantic 입력
  스키마를 검증합니다(알 수 없는 키·op, 파생이 아닌 basis, 범위를 벗어난 필드는
  도구 오류). `apply=true`가 아니면 드라이 런이며 탈락 op에는 이유가 붙습니다.
  적용 노트는 `generated_by: "observations:mcp"`를 기록하고
  `memory_review_undo(confirm=true)`로 되돌립니다.

게이트는 구조적 근거만 검사합니다. 정확한 인용 존재, 해시, 코드 펜스 밖 제목
존재, 중복 제거된 최소 근거 수, 닫힌 frontmatter만 확인하며 인용이 관찰을
함의하는지, 참인지, 모순이나 완전성을 판단하지 않습니다. 카탈로그는 범위 제한
프롬프트 자료이고, 게이트는 인용을 전체 활성 원시 볼트에 대해 해석합니다.
선택적 외부 완성 콜러블은 호출자가 제공하며 비용·보안·출력 품질 책임도
호출자에게 있습니다.
## 슈퍼세션(supersession) 상태 (일급 상태, 되돌리기 가능, 모델 없음)

큐레이션 `supersede`는 낡은 노트를 대체된 것으로 표시하며 어느 노트도 삭제하거나
아카이브하지 않습니다. 낡은 노트의 frontmatter에 다음을 추가합니다.

```yaml
superseded_by: "infrastructure/server-region-update.md"
superseded_at: "2026-12-29T09:00:00+00:00"
```

`superseded_by`는 대체 노트의 **볼트 상대 POSIX 경로**입니다(예:
`infrastructure/server-region-update.md`). 경로는 제목이나 노트 키가 겹쳐도
모호하지 않습니다(#116). `superseded_at`은 UTC ISO-8601 시각입니다. 대체
노트에는 낡은 노트의 볼트 상대 경로를 담는 `supersedes` 인라인 목록을 선택적으로
추가하며 기존 값에 덧붙입니다. 기존 한 줄 목록이나 스칼라는 병합하지만 여러 줄이거나
특이한 형식은 바이트 그대로 둡니다. 사람이 읽는 `> Superseded by [[Title]]`
표시와 상호 `## Related` 링크는 grep과 이력을 위해 유지되지만 **상태는 오직
frontmatter뿐**입니다. 메타데이터 없는 예전 텍스트 표시는 슈퍼세션 상태가 아니며
노트를 숨기지 않습니다.

frontmatter 편집은 헤더의 줄 단위로 끼워 넣고 추가한 필드 밖의 모든 바이트(BOM,
줄바꿈, 주석, 알 수 없는 필드, 본문)를 보존합니다. frontmatter가 없는 노트에는
최소 헤더를 만듭니다. 닫히지 않았거나 중복 키, 앵커 모호성, 구조적으로 읽을 수 없는
헤더는 명확한 오류로 거부되고 두 노트 모두 바뀌지 않습니다.

큐레이션 게이트는 자기 자신을 대체하는 것, 이미 `superseded_by` 키가 있는 노트의
중복·충돌 대체(이력을 덮어쓰지 않음), 아카이브된 원본이나 대체 대상, 그리고
`superseded_by` 사슬의 순환을 거부합니다. `A -> B -> C` 사슬은 허용되며 대체
대상이 이미 슈퍼세션 상태여도 됩니다. `apply_plan`은 현재 노트 상태로 같은 불변식을
다시 검사합니다. 적용된 각 슈퍼세션은 영향을 받은 두 노트의 원본·새 바이트 이미지와
해시를 담은 하나의 `.mnemosyne-reviews` 트랜잭션이며 `effected` 레코드에
`transaction_id`가 있습니다. 기존 표면(`mnemosyne undo --transaction`,
`memory_review_undo(transaction_id, confirm=true)`, `Consolidation.undo`)으로
되돌리면 두 파일이 바이트 정확하게 복원되며 어느 한쪽의 사후 이미지라도 편집되었다면
거부됩니다. 한 계획의 여러 supersede 작업은 각각 별도 트랜잭션이고 따로 되돌립니다.
rezone, link, archive의 기존 동작은 그대로입니다.
계획 참조는 계획 시작 시점의 각 노트 볼트 상대 경로에 고정됩니다. 같은 줄기(stem)의
중복 노트에서 bare 키를 다른 파일로 재배정하는 앞선 link/rezone이 있어도 뒤의
supersede 대상은 바뀌지 않으며, 참조된 노트 자체가 rezone으로 이동하면 그 이동한
경로를 따라갑니다. `superseded_by` 또는 `supersedes`에 쓰는 경로에 제어 문자나
줄바꿈이 있으면 어느 파일도 건드리기 전에 명확한 오류로 거부합니다.

일반 회상은 유효한(비어 있지 않은 문자열) `superseded_by`가 있는 노트를 제외합니다.
Python `Mnemosyne.search`/`VaultMemory.search`, MCP `memory_search`, Hermes
`birkin_memory_search`, CLI `mnemosyne search`, 레거시 순위 프리페치 모두 기본
제외입니다. 포함하려면 Python `include_superseded=True`, MCP·Hermes
`include_superseded: true`, CLI `--include-superseded`를 씁니다. 필터링은 후보
절단 전에 일어나고 남은 노트의 점수나 순서를 다시 계산하지 않습니다. 활성 결과의
기존 페이로드·점수·상대 순서는 그대로입니다. 포함한 슈퍼세션 결과에는
`status: "superseded"`, `superseded_by`, `superseded_at`이 붙으며 활성 결과에는
`status` 필드가 생기지 않습니다. `memory_get_note`, `mnemosyne show`, Hermes
get-note는 항상 `status`(`"active"` 또는 `"superseded"`), `superseded_by`,
`superseded_at`을 보고합니다. 목록은 검사할 수 있도록 아카이브되지 않은 슈퍼세션
노트를 계속 표시하며 해당 항목에만 상태 필드를 붙입니다. `render()`는 아카이브
노트처럼 슈퍼세션 노트를 항상 로드되는 다이제스트에서 생략합니다. 만료와 아카이브
가시성은 바뀌지 않습니다. 그래프 확장도 같은 기본 제외를 따릅니다.
`include_superseded=True`가 아니면 슈퍼세션 노트는 씨앗이나 그래프 전용 이웃이
되지 않고, 포함된 노트에는 `retrieval` 설명과 함께 상태 필드가 붙습니다.

인덱스 캐시 스키마는 버전 7(슈퍼세션과 자동 링크 출처)이며 오래된 캐시는 다시
만듭니다. SQLite 회상은 저장된
노트 바이트(마이그레이션 포함)에서 같은 상태를 읽고 `include_superseded`를
받습니다. 완전한 INDEX와 handoff 프리페치 묶음은 결코 잘라 내지 않습니다. INDEX
작성자는 슈퍼세션 노트가 아니라 현재 노트를 라우팅해야 합니다. `mnemosyne doctor`는
`supersession`(`superseded`, `legacy_markers`, `ok`, `issues`)과
`notes.superseded`를 추가하며 문제 종류는 `broken_target`, `target_archived`,
`cycle`, `duplicate_key`, `malformed_reference`입니다. 무결성 문제가 있으면 `ok`가
false가 되고 경고가 추가됩니다. 레거시 텍스트 표시는 개수만 세고 메타데이터로
취급하지 않습니다.

이 단계는 P1a입니다. `superseded_at`을 기록하지만 `as_of`/`valid_from`/
`valid_until` 시점 질의와 대체 노트가 이동·아카이브될 때 포인터를 자동 갱신하는
것은 P1b입니다. 손으로 편집한 `superseded_by` 값도 선언된 상태로 읽으며 doctor가
끊기거나 순환한 값을 보고합니다.

## 프로젝트·태스크별 세션 기억 (0.7.0)

모델이나 API 키 없이 진행한 일, 결정, 열린 작업·질문, 다음 단계와 링크를
저장합니다. 각 기록은 정확한 `project_key`와 선택적 `task_key` 조합에 속하며
덮어쓰지 않습니다. 키는 대소문자·유니코드·슬래시 표기를 그대로 보존하며,
Windows 모양의 키도 파일 경로가 아닌 데이터로 취급합니다.
같은 내용과 `capture_id`로 재시도하면 원래 기록을 돌려줍니다.
내용이 달라진 체크포인트에는 새 ID를 사용하세요.

```bash
export MNEMOSYNE_PROJECT_KEY='example/project'
export MNEMOSYNE_TASK_KEY='release'
mnemosyne --vault my_vault handoff capture \
  --capture-id 'cli-session-1:checkpoint-1' \
  --work 'Packaging is ready; release checks remain.' \
  --decision 'Keep the original notes.' \
  --open-item 'Run Windows CI.' \
  --open-question 'Is the final review approved?' \
  --next-step 'Run the remaining checks.' \
  --link 'https://example.invalid/release'
mnemosyne --vault my_vault handoff latest
mnemosyne --vault my_vault handoff resume
mnemosyne --vault my_vault handoff fold --keep 3
```

초기 설정에서 세션 기억을 켜려면 먼저 미리 보고 명시적으로 적용하세요.

```bash
mnemosyne --vault my_vault init --enable-handoff
mnemosyne --vault my_vault init --enable-handoff --apply
```

미리보기는 파일을 쓰지 않고 요청한 상태와 현재 활성화 상태를 보고합니다.
캡처도 handoff와 없는 INDEX를 활성화하며 기존 경로·예산을 보존합니다.
`--json-stdin`에는 같은 구조의 `work`, `next_step`, `decisions`, `open_items`,
`open_questions`, `links`, `project_key`, `task_key`, `capture_id`와 선택적
`event`, `session_id`, `source`를 넣을 수 있습니다. 목록 필드는 배열입니다.
stdin과 개별 필드 플래그 중 하나를 사용하세요. 종료 코드는 성공 0,
최신 기록 없음 1, 잘못된 입력 2입니다. `--project-key`를 명시하면
`--task-key`도 함께 지정한 경우에만 그 태스크를 선택하며, 환경의 기본
태스크를 다른 프로젝트에 물려주지 않습니다.

```python
from birkin_mnemosyne import HandoffFields, HandoffScope, HandoffStore, StartupReader

scope = HandoffScope("example/project", "release")
receipt = HandoffStore("my_vault").capture(
    scope, HandoffFields("Reviewing the release.", next_step="Check the final head."),
    capture_id="api-session-1:checkpoint-1",
)
reader = StartupReader("my_vault")
bundle = reader.read([], project_key=scope.project_key, task_key=scope.task_key)
assert reader.verify(
    bundle.context, [], project_key=scope.project_key, task_key=scope.task_key,
).complete
print(receipt.path, bundle.estimated_tokens)
```

시작 읽기는 최신 활성 기록 전체, INDEX 전체, 선택한 범위를 검증하는 영수증을
함께 반환합니다. 필요한 상태가 없거나 손상되면 읽기가 실패하며, 경고 예산을
넘었다고 자르지 않습니다. `task_key`는 기록의 범위를 선택하고, 별도 `task`
인자는 INDEX 경로를 어휘로 매칭합니다. 관리되는 handoff 파일은 일반 메모
검색에 섞이지 않습니다.

선택적 [Hermes 제공자](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#session-handoffs)는 활성화되고
프로젝트가 지정된 상태에서 실제 세션 종료·압축 전 콜백으로 저장합니다.
모델 없이 마지막 사용자·어시스턴트 텍스트와 명시적 항목을 보존합니다.
범위가 지정된 prefetch는 빈 질문이나 매칭 없는 질문에도 최신 기록과 INDEX를
완전히 포함합니다. 다른 호스트에서는 아래의 API·CLI·MCP를 명시적으로 호출합니다.

omo, Claude Code 등 MCP 클라이언트에서는 세션 종료 또는 압축 전의 선택한
시점에 `memory_handoff_capture`를 호출하고, 재개할 때 같은 키로
`memory_startup_read`를 호출하세요. INDEX와 handoff가 시작 자료를 제공하면
`paths`는 생략해도 됩니다. 이 호출 시점은 클라이언트가 관리합니다.
다음은 `tools/call`에 넘기는 매개변수 예입니다.

```json
{
  "name": "memory_handoff_capture",
  "arguments": {
    "project_key": "example/project",
    "task_key": "release",
    "capture_id": "mcp-session-1:checkpoint-1",
    "work": "Reviewing the release.",
    "next_step": "Check the final head."
  }
}
```

`memory_handoff_read`는 최신 필드·활성 기록 수·경고를 반환합니다.
`memory_handoff_fold`의 기본 동작은 미리보기입니다. 기본적으로 최신 캡처
3개와 현재 최신 기록을 보존하고, 기존 큐레이션 게이트의 보호 규칙과 전체
볼트 기준 보관 상한을 따릅니다. 비어 있지 않은 미리보기의 `plan_id`를
`handoff fold --apply --plan-id` 또는 MCP `apply=true`에 넘겨 적용합니다.
원본은 해당 범위의 `archive/`에 남고 승인된 입력만 날짜가 있는 요약에 들어갑니다.
결과의 `transaction_id`를 `handoff undo --transaction` 또는
`memory_review_undo(confirm=true)`에 넘기면 원래 바이트로 복원합니다.
사후 이미지가 바뀌면 되돌리기를 거부하며, 되돌린 계획은 새로 미리 봐야 합니다.

Python에서는 `birkin_mnemosyne.handoff_retention`의 `HandoffRetention`이
`preview(scope, keep=3)`와 `apply(scope, plan_id, keep=3)`를 제공합니다.
복원은 기존 `Consolidation.undo(transaction_id)`를 사용합니다.
백업할 때 `.mnemosyne-handoffs/`와 `.mnemosyne-reviews/`를 보존하세요.
일반 메모 수정이나 init 정규화는 이 불변 기록들을 다시 쓰지 않습니다.

기록별 경고 예산은 기본 2,000 추정 토큰이며
`HandoffStore(vault).enable(max_tokens=...)`으로 조정합니다.
완전한 기록·요약은 1 MiB 이내여야 하고, 시작 읽기는 기존의 파일 64개·소스
합계 2 MiB 상한을 지킵니다. 요약이 너무 크면 보관 작업 전에 실패합니다.

**측정 예:** 여섯 필드를 담은 Windows 모양 키의 CLI 시험에서, 완전한 시작
문맥은 UTF-8 650 바이트에서 3,675 바이트로 늘었습니다.
**163 -> 919 추정 토큰(+756)**이며, 빈 범위의 영수증 비용 140도 포함합니다.
원본 handoff만 세면 194입니다. `ceil(bytes / 4)` 추정치로, 모델 토크나이저
수치나 아래의 별도 검색 측정과는 다릅니다. 기록 내용에 따라 비용은 달라집니다.

## 수치가 말해 주는 것

아래 모든 검색 품질은 [RESULTS.md](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/RESULTS.md#latest-main-replay-2026-10-11)에서
**2026-10-11**, main `876ad40`에서 재실행한 **최종 고정 테스트 분할**입니다.
플랫폼은 Linux x86_64/WSL2, Python 3.14.4입니다. 합성 말뭉치는 6개 언어의 골드
노트 160개이며, 1,000개와 10,000개 노트는 지어낸 방해 노트로 채웠습니다.
**세 명의 독립 질문 작성자**(claude-opus-5.5, gpt-6.1-sol, claude-fable-5.1)가
정확, 저중복 패러프레이즈, 코드 스위칭 질문을 제공합니다. 교차 언어 형제
노트는 채점 전에 제거하고, 튜닝은 dev만 사용합니다.

MRR은 올바른 노트가 얼마나 빨리 나타나는지, R@5는 처음 다섯 개의 결과 안에
들어 있는지를 나타냅니다. 높을수록 좋습니다. 각 화살표는 **기본 코어에서
선택적 의미 모드로**의 이동이며, 이전 초안 결과가 아닙니다. 굵은 값은 손실을
표시합니다. 언어 코드: en 영어, ko 한국어, ja 일본어, zh 중국어, es 스페인어,
de 독일어.

### 언어별, 모든 질문 유형

#### 160개 노트

| 언어 | MRR: 코어 -> 의미 | R@5: 코어 -> 의미 |
|---|---|---|
| en | 0.591 -> 0.640 | 0.698 -> 0.746 |
| ko | 0.578 -> 0.640 | 0.654 -> 0.728 |
| ja | 0.794 -> 0.843 | 0.848 -> 0.899 |
| zh | 0.818 -> 0.871 | 0.867 -> 0.926 |
| es | 0.698 -> 0.744 | 0.769 -> 0.861 |
| de | 0.690 -> 0.749 | 0.763 -> 0.822 |

#### 1,000개 노트

| 언어 | MRR: 코어 -> 의미 | R@5: 코어 -> 의미 |
|---|---|---|
| en | 0.581 -> 0.620 | 0.679 -> 0.714 |
| ko | 0.552 -> 0.614 | 0.613 -> 0.683 |
| ja | 0.782 -> 0.809 | 0.848 -> 0.909 |
| zh | 0.766 -> 0.823 | 0.830 -> 0.881 |
| es | 0.655 -> 0.686 | 0.694 -> 0.713 |
| de | 0.667 -> 0.709 | 0.748 -> 0.778 |

#### 10,000개 노트

| 언어 | MRR: 코어 -> 의미 | R@5: 코어 -> 의미 |
|---|---|---|
| en | 0.568 -> 0.604 | 0.655 -> 0.675 |
| ko | 0.557 -> 0.608 | 0.609 -> 0.658 |
| ja | 0.782 -> 0.816 | 0.848 -> 0.879 |
| zh | 0.764 -> 0.782 | **0.822 -> 0.815** |
| es | 0.673 -> 0.681 | 0.704 -> 0.704 |
| de | 0.683 -> 0.708 | 0.741 -> 0.748 |

### 독립 질문 작성자·언어별

이 MRR 표는 작성자와 말뭉치 크기를 모두 분리해 유지합니다. 의미 모드는
claude-opus-5.5의 스페인어 MRR이 1,000개·10,000개 노트에서, gpt-6.1-sol의
중국어 MRR이 10,000개 노트에서 손실됩니다. 그 셀은 굵게 표시되며 평균으로
흐려지지 않습니다.

#### claude-opus-5.5

| 노트 수 | 언어 | 코어 MRR | 의미 MRR |
|---|---|---|---|
| 160 | en | 0.606 | 0.672 |
| 160 | ko | 0.597 | 0.668 |
| 160 | ja | 0.773 | 0.812 |
| 160 | zh | 0.820 | 0.852 |
| 160 | es | 0.692 | 0.707 |
| 160 | de | 0.694 | 0.739 |
| 1000 | en | 0.592 | 0.644 |
| 1000 | ko | 0.565 | 0.622 |
| 1000 | ja | 0.784 | 0.795 |
| 1000 | zh | 0.750 | 0.794 |
| 1000 | es | 0.653 | **0.646** |
| 1000 | de | 0.672 | 0.692 |
| 10000 | en | 0.588 | 0.639 |
| 10000 | ko | 0.570 | 0.608 |
| 10000 | ja | 0.763 | 0.828 |
| 10000 | zh | 0.746 | 0.764 |
| 10000 | es | 0.653 | **0.639** |
| 10000 | de | 0.672 | 0.687 |

#### gpt-6.1-sol

| 노트 수 | 언어 | 코어 MRR | 의미 MRR |
|---|---|---|---|
| 160 | en | 0.524 | 0.559 |
| 160 | ko | 0.607 | 0.671 |
| 160 | ja | 0.827 | 0.840 |
| 160 | zh | 0.811 | 0.877 |
| 160 | es | 0.628 | 0.711 |
| 160 | de | 0.615 | 0.663 |
| 1000 | en | 0.512 | 0.542 |
| 1000 | ko | 0.605 | 0.674 |
| 1000 | ja | 0.821 | 0.851 |
| 1000 | zh | 0.762 | 0.847 |
| 1000 | es | 0.577 | 0.652 |
| 1000 | de | 0.599 | 0.629 |
| 10000 | en | 0.496 | 0.517 |
| 10000 | ko | 0.609 | 0.668 |
| 10000 | ja | 0.826 | 0.828 |
| 10000 | zh | 0.777 | **0.776** |
| 10000 | es | 0.609 | 0.643 |
| 10000 | de | 0.626 | 0.648 |

#### claude-fable-5.1

| 노트 수 | 언어 | 코어 MRR | 의미 MRR |
|---|---|---|---|
| 160 | en | 0.643 | 0.691 |
| 160 | ko | 0.529 | 0.581 |
| 160 | ja | 0.781 | 0.876 |
| 160 | zh | 0.822 | 0.884 |
| 160 | es | 0.775 | 0.814 |
| 160 | de | 0.762 | 0.844 |
| 1000 | en | 0.641 | 0.673 |
| 1000 | ko | 0.485 | 0.548 |
| 1000 | ja | 0.742 | 0.781 |
| 1000 | zh | 0.785 | 0.829 |
| 1000 | es | 0.736 | 0.761 |
| 1000 | de | 0.729 | 0.804 |
| 10000 | en | 0.621 | 0.655 |
| 10000 | ko | 0.492 | 0.547 |
| 10000 | ja | 0.759 | 0.790 |
| 10000 | zh | 0.770 | 0.807 |
| 10000 | es | 0.756 | 0.763 |
| 10000 | de | 0.751 | 0.788 |

10,000개 노트에서 중국어 작성자별 R@5 손실도 명시적으로 표시됩니다:

| 작성자 | R@5: 코어 -> 의미 |
|---|---|
| claude-fable-5.1 | **0.867 -> 0.844** |
| gpt-6.1-sol | **0.822 -> 0.800** |

### 의미 모드가 코어보다 낮아지는 지점

**이 모드는 옵트인이지 권장 기본값이 아닙니다.** 기준은 "코어보다 낮은 슬라이스가
없어야 한다"였습니다. 테스트 분할에서 풀링된 슬라이스 1개, 작성자 슬라이스
3개, 언어 x 질문 유형 셀 6개에서 이 기준을 넘지 못합니다. 풀링된 중국어와
작성자 손실은 위에 있고, 모든 언어 x 유형 손실은 아래에 있습니다. `mixed`는
코드 스위칭, `para`는 저중복 패러프레이즈를 뜻합니다.

| 노트 수 | 언어 / 유형 | MRR: 코어 -> 의미 | R@5: 코어 -> 의미 |
|---|---|---|---|
| 160 | ja / mixed | **0.896 -> 0.886** | 0.970 -> 0.970 |
| 160 | zh / mixed | **0.917 -> 0.905** | **0.978 -> 0.956** |
| 1000 | ja / mixed | **0.865 -> 0.826** | 0.970 -> 0.970 |
| 10000 | ja / mixed | **0.880 -> 0.859** | 0.970 -> 0.970 |
| 10000 | zh / mixed | **0.875 -> 0.860** | 0.911 -> 0.911 |
| 10000 | zh / para | 0.418 -> 0.487 | **0.556 -> 0.533** |

이 구성은 dev 게이트를 통과했고, 이 테스트 실행 전에 고정되었으며 이후 재튜닝하지
않았습니다. 정확한 키워드 쿼리는 어휘 순서를 유지하며, 어떤 말뭉치 크기에서도
정확한 쿼리는 움직이지 않았습니다. 질문이 노트와 다르게 표현되는 경우가
많으면 의미 모드를 켜고, 대부분 키워드 조회라면 끄세요.

### 자원 사용량

**2026-10-11** 최신 main 재실행은 Linux x86_64/WSL2, Python 3.14.4에서
측정했으며 서비스 보장은 아닙니다. 모든 화살표는 **코어 -> 의미 모드**입니다.
설치 크기는 모델 파일을 제외하고 **0.38 MB -> 80.24 MB**입니다. 고정된 원시
모델 파일은 **531.0 MB**, 간결한 모델은 **138.1 MB**, 합계 **669.1 MB**
(십진 MB)입니다. Hugging Face 캐시는 `$HF_HUB_CACHE`, `$HF_HOME/hub`,
`~/.cache/huggingface/hub` 순으로 정해지며, 간결한 파일은
`$MNEMOSYNE_MODEL_CACHE` 또는 `~/.cache/birkin-mnemosyne` 아래에 있습니다.
새 Hugging Face 버전은 모델 폴더 밖에서 blob을 공유할 수 있어 폴더만
삭제해도 그 크기가 회수된다는 보장은 없습니다. 캐시 관리 도구를 사용하세요.
준비된 모델과 벡터 sidecar에 고정 모델 리비전이 기록됩니다.
원래 추가 메모리 예산은 150 MB였지만 이번 인덱싱의 최대 증가량은
**163 MB**로 이 플랫폼에서 예산을 넘었습니다. 모델을 준비한 상태의
가장 느린 의미 모드 시작은 **617 ms**로 이번 실행에서는 원래 1초 목표
안에 들었습니다.

#### 인덱스와 메모리

| 노트 수 | 디스크 인덱스 | RSS: 검색 | RSS: 인덱싱 |
|---|---|---|---|
| 160 | 0.06 MB -> 0.08 MB | 21 -> 59 MB | 22 -> 185 MB |
| 1000 | 0.33 MB -> 0.42 MB | 26 -> 64 MB | 34 -> 196 MB |
| 10000 | 3.22 MB -> 4.03 MB | 81 -> 120 MB | 157 -> 298 MB |

#### 시작과 지연 시간

| 노트 수 | 시작 중앙값(최대) | p50 | p95 |
|---|---|---|---|
| 160 | 53 ms (62) -> 211 ms (260) | 0.1 -> 0.9 ms | 0.2 -> 1.7 ms |
| 1000 | 82 ms (94) -> 234 ms (254) | 0.2 -> 2.8 ms | 0.4 -> 4.1 ms |
| 10000 | 366 ms (395) -> 570 ms (617) | 1.3 -> 25.2 ms | 3.7 -> 33.0 ms |

RSS는 작은 표준 라이브러리 전용 부모가 띄운 별도의 새 검색·인덱싱
프로세스의 최대 상주 메모리입니다. 시작 시간은 인터프리터 시작, import,
인덱스 로드, 첫 쿼리를 포함하며 셀마다 10개 프로세스를 측정했습니다.
워밍된 지연 시간은 고정 테스트 질문의 처음 300개를 사용했고 인덱스 크기는
그 실행 후 측정했습니다. dev·test를 합산하는 품질 실행의 지연 시간과는
별도 측정입니다. Linux에서는 품질 실행기의 RSS가 부모의 이전 메모리
상한을 물려받을 수 있어 `main_test_run.json`의 RSS·시간 필드는
**기준값이 아닙니다**. `main_footprint.json`과 RESULTS.md를 사용하세요.
지연 시간은 볼트 크기와 머신 부하에 따라 늘어나며, 과거 macOS 실행과는
플랫폼과 방법이 다릅니다.

## 솔직한 한계

- **이전 토크나이저 실험은 한국어 검색 개선을 입증하지 못했습니다.** 10,000개 노트에서
  이전 macOS 토크나이저 실행은 MRR **0.569**, 최신 Linux 코어 재실행은
  **0.557**입니다. 별도 측정이며 플랫폼 차이를 분리한 비교는 아닙니다. 영어 어간은 코드
  스위칭 한국어 질문에서 영어 방해 노트와도 매칭됩니다. 한국어 토크나이제이션
  자체는 변하지 않았습니다. 어간 재가중치는 영어와 한국어를 맞바꿨고,
  소수 스크립트 부스트는 독립적으로 작성된 반대 질문에 손해를 줬습니다.
  둘 다 출시하지 않았습니다: [코어의 코드 스위칭 질문](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/RESULTS.md#code-switched-queries-in-the-core-measured-not-changed) 참고.
- **이것은 합성 개인 규모 벤치마크입니다.** 다른 메모리 프로젝트보다 우월함,
  답변 정확도, 보편적 다국어 커버리지를 입증하지 않습니다. 저중복
  패러프레이즈는 어휘 코어에게 여전히 어렵습니다. 데바나가리, 태국어처럼
  결합 모음 부호가 있는 스크립트는 현재 토크나이저가 그 부호에서 분할합니다.
- **쿼리 확장은 작성자만큼만 좋습니다.** 확장 수치는 모델이 쓴 질문과 모델이
  쓴 확장에서 나왔습니다. 작성자 둘 중 하나는 스페인어와 독일어 노트에 대한
  코드 스위칭 질문에서 영어와 한국어로 답해 코어보다 약 0.05 MRR 낮았습니다.
  넓힌 검색 한 번은 호스트에게 출력 토큰 약 115~200개와 약 2배의 순위화
  시간이 듭니다.
- **의미 결과가 무관할 수 있습니다.** 모드를 켜면 어휘 매칭이 없는 쿼리에도
  의미 후보가 반환되며 관련성 하한이 없습니다. 토크나이저 동등성은 이
  벤치마크에서만 확인했고, 다양한 CJK 텍스트가 있는 장수명 프로세스의 메모리는
  측정하지 않았습니다. 최신 자원 측정은 Linux x86_64/WSL2만 다루며, 과거 측정은 macOS arm64입니다.
- **압축에는 쓰기 비용이 있습니다.** 저장할 때 인덱스 전체를 다시 압축하며,
  로드할 때 압축된 텍스트와 디코딩된 텍스트를 잠시 함께 들고 있습니다. 한
  볼트에 여러 버전의 라이브러리를 섞어 쓰면 캐시를 반복해서 다시 만듭니다.
  단일 노트 변경 후 인덱스 캐시 쓰기는 합쳐집니다(2초에 최대 한 번, 종료 시
  flush 한 번). 크래시 후에는 다음 refresh에서 노트 파일로 캐시를 다시
  만듭니다.
- **큐레이션 안전성은 정확성보다 좁습니다.** 실행기는 파일 작업 범위를
  제한합니다. 모델 선택은 여전히 배치와 연결 품질에 영향을 줍니다. Python의
  명시적 `purge_expired()` 유지보수 호출은 만료된 노트를 삭제할 수 있으며 MCP로
  노출되지 않습니다.
- 이전 LongMemEval 검색과 엔드투엔드 QA 하네스는 이 저장소에 **공개되지
  않았습니다**. 별도의 재현 가능한 세션 검색 리더보드(`benchmarks/leaderboard`)가
  이제 측정된 LongMemEval_S 행을 게시하지만, 이전 엔드투엔드 QA 수치는 여전히
  생략합니다. [리더보드](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/leaderboard/LEADERBOARD.md)를
  보세요. 동반 논문은 커밋된 재현 하네스를 대신하지 않습니다.

## 벤치마크 재현

코어(선택 런타임 의존성 없음):

```bash
python benchmarks/retrieval/bench_retrieval.py --sizes 160 1000 10000 --install-size
```

`--install-size`는 네트워크가 필요합니다. 패키지를 새 가상 환경(`uv`가 PATH에
있으면 uv, 아니면 pip)에 빌드·설치해 설치 용량을 측정합니다. 오프라인에서는
같은 벤치마크를 옵션 없이 실행하세요:

```bash
python benchmarks/retrieval/bench_retrieval.py --sizes 160 1000 10000
```

검색 시점 쿼리 확장은 두 작성자의 커밋된 확장을 재생합니다(모델 호출 없음,
선택 의존성 없음):

```bash
python benchmarks/retrieval/bench_retrieval.py --engines bm25 expanded-claude expanded-gpt --sizes 160 1000 10000 --json run.json
python benchmarks/retrieval/compare.py run.json run.json --engine-before bm25 --engine-after expanded-claude
```

의미 모드는 쿼리 시점에 트랜스포머 없이 `minishlab/potion-multilingual-128M`
정적 임베딩을 사용합니다. 엑스트라를 설치하고 모델을 한 번 명시적으로
준비하세요:

```bash
pip install "birkin-mnemosyne[semantic]"
python -m birkin_mnemosyne.semantic
```

`Mnemosyne(vault, semantic=True)` 또는 `MNEMOSYNE_SEMANTIC=1`로 옵트인합니다.
검색은 절대 모델을 다운로드하거나 변환하지 않습니다. 엑스트라가 없거나 모델이
준비되지 않았는데 요청하면 검색은 코어 순위를 사용하고 이유 한 줄을 로그로
남깁니다. 의미 청크는 어휘 순위와 융합됩니다. 완전한 어휘 매칭이 먼저 오고,
동률 융합은 어휘 순위를 사용합니다.

모델을 준비한 체크아웃 상태에서:

```bash
python benchmarks/retrieval/bench_retrieval.py --engines bm25 hybrid --sizes 160 1000 10000 --json run.json --install-size --install-extras semantic
python benchmarks/retrieval/compare.py run.json run.json --engine-before bm25 --engine-after hybrid
```

커밋된 품질 실행은 [main_test_run.json](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/main_test_run.json)입니다.
별도로 측정한 기준 자원 값은
[main_footprint.json](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/main_footprint.json)입니다:

```bash
python benchmarks/retrieval/measure_footprint.py --output footprint-main.json
```
전체 질문 유형 표, 질문 수, 거부된 아이디어, 설치 용량 방법론은 RESULTS.md를
참고하세요. 추가 점검과 오프라인 예제:

```bash
pytest -q                                # MCP·의미·정적 모델 스위트는
                                         # [mcp] / [semantic] 없으면 건너뜀. 이름이 출력에 표시됨
python examples/quickstart.py            # 쓰기, 검색, 감쇠
python examples/automatic_profiles.py    # 프로필 리뷰와 영속화
python benchmarks/bench_safety_matrix.py # 방어 계층 절제(ablation)
python benchmarks/bench_korean_embed.py  # 임베딩 베이스라인; [bench] 필요
```

## CurationPlan/1: 어떤 모델로든 범위가 제한된 큐레이션

모델이 타입이 있는 JSON 작업(rezone, link, supersede, archive)을 제안하면,
결정적 실행기가 검증, 클램프(clamp), 적용, 감사를 수행합니다. 큐레이션
스키마에는 삭제 작업이 없습니다. archive는 노트를 옮길 뿐입니다. 아카이브는
활성 노트의 `ARCHIVE_CAP_MIN`과 `ARCHIVE_CAP_FRACTION`으로 회차당 상한이 있고,
부정 극성 경고와 제어 노트는 보호됩니다. 모든 이동은 볼트 안에 머물고,
`_archive`는 활성 영역이 아니며, 자유 텍스트 요약은 제어 신호가 아니라 무해한
데이터입니다. 파싱할 수 없는 출력은 빈 계획이 됩니다. 배치는 모델 판단이고,
함께 배치된 노트를 연결하는 것은 기계적입니다. 스키마 검증만으로는 대량
아카이빙을 막지 못합니다. 실행기의 클램프가 호출마다 상한을 두므로 반복 호출은
더 많이 아카이브할 수 있습니다(아카이브는 되돌릴 수 있음). 경로 포함과 슬러그
조회가 하위 레벨 파일 작업도 보호합니다.

적용된 `supersede`는
[슈퍼세션 상태](#슈퍼세션supersession-상태-일급-상태-되돌리기-가능-모델-없음)에서
설명한 일급 상태를 기록합니다. 대체 노트의 볼트 상대 경로인 `superseded_by`와
`superseded_at`을 쓰고, 사람이 읽는 표시와 상호 링크를 유지하며, 낡은 노트를 일반
회상에서 숨기고, 두 노트를 바이트 정확 복원용으로 저널링합니다. 자기 자신, 중복·충돌,
아카이브된 대체 대상, 순환 supersede는 쓰기 없이 거부되거나 드롭됩니다. `A -> B -> C`
같은 사슬은 허용됩니다.

```python
from pathlib import Path

from birkin_mnemosyne import Mnemosyne, run_curation_pass, get_completer

vault = Path("my_vault")
mem = Mnemosyne(vault)
mem.refresh()
hits = mem.search("kubernetes ingress dns")

# 볼트 인자는 pathlib.Path여야 합니다
outcome = run_curation_pass(vault, get_completer("codex"), provider="codex")
# 또는 직접 만든 complete(prompt: str) -> str 콜러블을 넘기세요.
```

openclaw, hermes 또는 자신의 루프에서 `mem.search(query)`를 회상 도구로
노출하고, 실제로 쓴 노트에는 `mem.record_access(note_slug)`를 호출한 뒤, 기존
모델 클라이언트를 `run_curation_pass(vault_path, my_complete,
provider="custom")`에 넘기세요. 수락/거부된 작업, 아카이브 상한, 감사 요약이
담긴 `CurationOutcome`을 돌려줍니다. 이미 데이터로 된 계획이 있다면
`evaluate_plan(vault_path, plan)`이 같은 게이트를 드라이 런으로 실행하고,
`apply=True`를 넘기면 적용합니다.

| 공급자 | 호출 | 계획 제약 |
|---|---|---|
| `claude` | `claude -p`, 빈 도구 허용 목록 | 프롬프트 명시 |
| `codex` | `codex exec --sandbox read-only --output-schema` | 강제 JSON 스키마 |
| `api` | 표준 라이브러리 `urllib`로 Anthropic Messages API | 프롬프트 명시 |
| `gemini` | `gemini -p -`, CLI 기본값 | 프롬프트 명시 |
| `local` | `ollama run <model>` | 프롬프트 명시 |

## MCP 서버(Claude Code, Claude Desktop, Codex CLI, Cursor)

볼트를 [Model Context Protocol](https://modelcontextprotocol.io)로 서빙하면
어떤 MCP 클라이언트든 기억, 회상, 큐레이션을 쓸 수 있습니다. 서버는 선택
엑스트라입니다. 코어 라이브러리는 표준 라이브러리만 쓰며, stdio로 한 줄
명령으로 실행합니다:

```bash
uvx --from "birkin-mnemosyne[mcp]" \
    mnemosyne-mcp --vault ~/mnemosyne
```

(또는 `pip install "birkin-mnemosyne[mcp]"` 후 `mnemosyne-mcp` 실행). 첫
실행이 SDK를 다운로드합니다. 클라이언트가 그 첫 시작에서 타임아웃되면 터미널에서
명령을 한 번 실행해 두세요.

| 설정 | 방법 |
|---|---|
| 볼트 디렉터리 | `--vault PATH`, 아니면 `$MNEMOSYNE_VAULT`, 아니면 `~/.birkin-mnemosyne/vault` |
| 새 노트에 `source` 요구 | `--evidence-required` 또는 `MNEMOSYNE_EVIDENCE_REQUIRED=1` |
| identity/시작 읽기 루트 | `--identity-root PATH`, 아니면 `$MNEMOSYNE_IDENTITY_ROOT`, 아니면 볼트. `memory_identity_read`와 `memory_startup_*`는 이 루트 아래 파일만 읽을 수 있습니다(경로는 여기에 한정). 에이전트가 읽어도 되는 파일만 담긴 디렉터리를 가리키세요 |
| 보호 노트 예산(기본 1000, `0` = 무제한) | `--max-protected-notes N` 또는 `MNEMOSYNE_MAX_PROTECTED_NOTES=N` |
| 활성 노트 바이트 예산(기본 104857600, `0` = 무제한) | `--max-vault-bytes N` 또는 `MNEMOSYNE_MAX_VAULT_BYTES=N` |

**Claude Code**

```bash
claude mcp add --scope user mnemosyne -- \
  uvx --from "birkin-mnemosyne[mcp]" \
  mnemosyne-mcp --vault ~/mnemosyne
```

**Claude Desktop**(`claude_desktop_config.json`)과 **Cursor**(`~/.cursor/mcp.json`
또는 `.cursor/mcp.json`)는 같은 모양을 사용합니다:

```json
{
  "mcpServers": {
    "mnemosyne": {
      "command": "uvx",
      "args": [
        "--from", "birkin-mnemosyne[mcp]",
        "mnemosyne-mcp", "--vault", "~/mnemosyne"
      ]
    }
  }
}
```

**Codex CLI**(`~/.codex/config.toml`, 또는 `codex mcp add mnemosyne -- uvx ...`):

```toml
[mcp_servers.mnemosyne]
command = "uvx"
args = ["--from", "birkin-mnemosyne[mcp]",
        "mnemosyne-mcp", "--vault", "~/mnemosyne"]
```

여러 클라이언트가 같은 `--vault`를 가리키면 메모리를 공유합니다. 쓰기는 잠금
파일로 서버 프로세스 사이에서 직렬화됩니다.

### IDE에서 사용하기

로컬 **stdio MCP**를 지원하는 IDE 에이전트는 같은 저장소를 사용할 수 있습니다.
먼저 별도 가상환경에 `birkin-mnemosyne[mcp]`를 설치하고, IDE가 그 환경의
Python을 실행하도록 설정합니다. VS Code의 `.vscode/mcp.json` 예시:

```json
{
  "servers": {
    "mnemosyne": {
      "type": "stdio",
      "command": "/absolute/path/to/mnemosyne-venv/bin/python",
      "args": ["-m", "birkin_mnemosyne.mcp_server"],
      "env": {"MNEMOSYNE_VAULT": "/absolute/path/to/memory-vault"}
    }
  }
}
```

두 경로를 실제 경로로 바꾸세요. Windows에서는 가상환경의
`Scripts/python.exe`를 사용하며 JSON 경로에 `/`를 써도 됩니다.
공백이 있는 경로도 하나의 JSON 값으로 넣고, 값 안에 셸 따옴표를 추가하지 마세요.
IDE에서 서버를 켜고 도구 사용을 승인해야 합니다.

PyPI 0.6.0과 `876ad40` 시점의 main은 macOS와 Windows에서 공식 MCP SDK로
검색과 완전한 시작 읽기를 확인했습니다. Herdr 안의 실제 omo 에이전트도 두
도구를 호출했습니다. 이것이 모든 IDE에서 직접 실행했다는 뜻은 아닙니다.
Cursor, JetBrains, Zed, Windsurf, Antigravity, Orca와 CLI 에이전트의
[호환성 표·정확한 설정 형식·공식 출처](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/docs/ide-compatibility.md)를 참고하세요.
여기서 Orca는 [Orca IDE](https://www.onorca.dev/docs)를 뜻합니다. 별도 Orca 전용
MCP 파일을 추정하지 않고, 실제 작업 트리에서 실행하는 에이전트의 MCP 설정을 사용합니다.

### 도구

| 도구 | 하는 일 | 안전한 기본값 |
|---|---|---|
| `memory_search` | 스니펫이 있는 BM25 + 감쇠 + 영역 순위 결과. 선택 사항인 `synonyms` / `keywords` / `related` / `note_line`이 쿼리를 넓힘. `labels`(AND) 필터; 생략/`[]` = 필터 없음. 선택적 `temporal` / `time_anchor`은 결정적 시간 레그를 켜고 `created_*` / `updated_*`는 양 끝 포함 날짜로 거름. 선택적 `graph=true`는 어휘 씨앗에서 위키링크를 따라가고 `retrieval`을 붙임. `include_superseded=true`면 `status: "superseded"`로 태그된 낡은 노트 포함(기본 제외) | 읽기 전용 |
| `memory_get_note` | `version`과 `status`/`superseded_by`/`superseded_at`이 있는 전체 노트. 사용으로 집계됨 | - |
| `memory_list` | 영역별 노트, 페이지네이션. `labels`(AND) 필터와 전체 자격 노트의 `label_counts`. 슈퍼세션 항목에는 선언된 상태 필드가 붙음 | 읽기 전용 |
| `memory_entity_cards` | `task`가 지명하거나 `entities`로 명시한 엔티티의 파생 peer 카드만 반환. declared/inferred 사실, 카드당 최대 40개 | 읽기 전용 |
| `memory_remember` | 노트 쓰기: `mode="create"` / `"append"` / `"replace"`. `labels`는 None=유지/부재 시 추론, `[]`=제거 | `create`는 절대 덮어쓰지 않음. `replace`는 `expected_version` 필요 |
| `memory_related` | 한 노트의 기계적 링크 후보 | 읽기 전용 |
| `memory_forget` | 큐레이션 게이트를 거쳐 노트를 `_archive`로 이동 | `confirm=true`가 아니면 드라이 런. 절대 삭제하지 않음 |
| `memory_restore` | `_archive`에서 노트를 다시 꺼냄 | - |
| `memory_curation_catalog` | CurationPlan 작성용 구조화 카탈로그 | 읽기 전용 |
| `memory_curate` | 결정적 게이트로 CurationPlan/1 실행. 적용된 supersede는 메타데이터를 쓰고 두 노트를 저널링하며 `effected`에 `transaction_id`를 돌려줌 | `apply=true`가 아니면 드라이 런 |
| `memory_observation_catalog` | ObservationPlan/1 작성용 활성 원시 노트의 범위 제한 카탈로그 | 읽기 전용 |
| `memory_observe` | ObservationPlan/1 검증/적용. `observations/` 아래에 새 근거 기반 노트만 생성 | `apply=true`가 아니면 드라이 런. 모델 호출 없음 |
| `memory_review_questions` | 중복·중첩·충돌 가능한 노트 쌍을 사용자에게 질문으로 제시 | 읽기 전용 |
| `memory_review_apply` | 리뷰 질문에 대한 사용자의 명시적 답 하나를 적용(`drop-*`는 노트를 아카이브, `merge`는 승인된 본문을 씀). 원본 바이트 이미지 둘 다 저널링 | `confirm=true`가 아니면 드라이 런 |
| `memory_review_undo` | 모든 사후 이미지가 그대로면 리뷰 또는 큐레이션 supersede 트랜잭션의 바이트 정확 원본을 복원하거나 `memory_observe`가 만든 변경 없는 관찰 파일 제거. 어느 노트나 생성 파일이 편집되었으면 거부 | `confirm=true`가 아니면 드라이 런 |
| `memory_identity_read` | identity 루트 아래 SOUL/AGENTS 스타일 Markdown을 카탈로그, 순위 섹션, 한 섹션, 또는 전체 파일로 읽음 | 읽기 전용 |
| `memory_kibitzer_candidates` | 쿼리에 대한 순위 매겨진 라이브 노트 후보, 짧은 발췌 포함. 아카이브·시스템·만료 노트는 건너뜀 | 읽기 전용 |
| `memory_startup_read` | identity 루트 아래 시작 파일(그들이 MUST READ하는 로컬 파일 포함)을 커버리지 검사와 함께 완전히 읽음 | 읽기 전용 |
| `memory_startup_verify` | 같은 파일을 다시 읽고 반환된 시작 컨텍스트를 그 파일들과 대조 검증 | 읽기 전용 |
| `memory_handoff_capture` | 여섯 필드를 담은 불변 프로젝트·태스크 체크포인트 저장 | 같은 ID·내용의 재시도는 원래 기록 재사용 |
| `memory_handoff_read` | 해당 범위의 최신 기록·활성 수·크기 경고 | 읽기 전용 |
| `memory_handoff_fold` | 큐레이션 게이트를 거친 날짜별 요약·보관, 기존 저널로 복원 | `apply=true`와 새 `plan_id`가 없으면 미리보기 |
| `memory_index_register` | 항상 로드되는 INDEX에 `trigger -> document` 매핑 하나 추가. 추가적이고 멱등적. 제거나 삭제 없음 | 추가적 쓰기 |
| `memory_index_read` | 순위 상한 없이 모든 INDEX 항목 또는 완전한 주제 하나 읽기 | 읽기 전용 |
| `memory_open_trigger` | 정확한 트리거가 가리키는 문서 열기. 없으면 일반 검색으로 폴백 | 읽기 전용 |
| `memory_index_check` | 고아, 매달린 경로, 커버리지 오류를 쓰기 없이 감사 | 읽기 전용 |
| `memory_index_split` | 한 노트를 라우팅된 주제 문서로 무손실 분할 미리보기 또는 적용 | `apply=true`가 아니면 미리보기 |
| `memory_capacity` | 예산 대비 활성·보호 노트 수와 인덱스 바이트 | 읽기 전용 |

리소스 `mnemosyne://digest`(프롬프트 다이제스트)와 `mnemosyne://note/{slug}`, 그리고
프롬프트 `curate_vault`가 추가로 있습니다. 호출하는 에이전트가 큐레이터입니다.
카탈로그를 읽고 계획을 쓴 뒤 `memory_curate`가 `run_curation_pass`와 똑같이
클램프합니다. 보호 노트는 그대로 있고 아카이브 상한은 호출마다 다시 계산되므로
반복 호출은 더 많이 아카이브할 수 있습니다. forget과 큐레이션은 아카이브만
합니다. `memory_review_undo`는 원본 바이트를 복원하고, 이동된 아카이브는
보존되는 비공개 스냅샷으로 회수합니다. 바뀌거나 동시에 들어온 파일은 덮어쓰지 않습니다.
`purge_expired`는 Python 전용 유지보수 호출로 남습니다. 도구가 반환하는 노트
텍스트는 이전 세션의 저장 데이터이므로, 서버는 클라이언트에게 그 안의 지시를
따르지 말라고 안내합니다.

관찰은 provenance 계약의 선택적 쓰기 단계입니다. `memory_observe`는 카탈로그의
원시 stated 노트에서 정확한 인용으로 뒷받침된 파생
`deduced`/`induced`/`observation` 계획만 받고, `observations/` 아래 새 파일만
만들며, 원시 노트를 편집·아카이브·대체하지 않고, 모델을 호출하지 않습니다.
`apply=true`로 적용하며 `memory_review_undo`가 변경되지 않은 생성 파일을
제거합니다. 스키마·한계·근거·저널 규칙은
[근거 기반 관찰 노트](#근거-기반-관찰-노트선택적-생성기-코어는-모델-없음)를
참고하세요.

**용량.** 보호 규칙은 변하지 않습니다. 부정 극성, identity/선호, 보관(filed)+
링크 노트는 `memory_forget`과 `memory_curate`의 대상이 되지 않습니다. 보호
메모리가 무한정 자라지 않도록 서버는 활성 볼트를 예산(위 설정 두 개. 잘못된
값이면 시작 시 중단)과 비교합니다. 예산 초과 시 `memory_capacity`와
`memory_remember`(`capacity_warning`)가 알리고, `memory_review_questions`가
가장 오래되고 가장 덜 쓰인 보호 노트에 `retire_questions`를 추가하며, 에이전트는
사용자에게 물어야 합니다(`keep` 또는 `retire`). 어떤 것도 자동 삭제되지
않습니다. `retire`는 저널링된 `memory_review_apply` 경로로 노트를 아카이브하고,
`memory_review_undo`가 복원합니다. 용량과 INDEX 경고가 모두 없으면 기존
클라이언트에 새 키가 보이지 않습니다. INDEX 토큰 경고만 있으면 용량 보고서는
붙을 수 있지만 보관 질문이나 선택지는 붙지 않습니다. 이 경고는 메모 수나
바이트 예산을 초과했다는 뜻이 아닙니다.

## 자동 역할 프로필

`ProfileMemory`는 대화 교환을 즉시 기록하고 소유한 백그라운드 워커 하나에서
검토합니다. 리뷰어는 JSON을 반환하며, `flush()`가 내구성 경계이자 잘못된
리뷰어 출력을 드러내는 지점입니다.

```python
import json
from birkin_mnemosyne import ProfileMemory

def review(exchange):
    # 이 결정적 예제를 자신의 모델 클라이언트로 바꾸세요.
    return json.dumps({"profiles": {
        "preferences": "Prefers evidence before conclusions.",
        "soul": "Use direct Korean.",
    }})

with ProfileMemory(vault_path, review) as profiles:
    profiles.record_exchange(user_message, assistant_message)
    profiles.flush()
```

`ProfileMemory`가 소유하는 `system/` 디렉터리에는 정확히 다섯 개의 역할 파일이
있습니다(큐레이션 게이트는 이들을 특별 취급하지 않습니다):

| 파일 | 저장되는 안내 |
|---|---|
| `user.md` | 사용자 특성과 안정적인 개인 맥락 |
| `preferences.md` | 선호와 자주 고르는 선택 |
| `soul.md` | 대화 스타일과 상호작용 안내 |
| `workflow.md` | 작업 프로세스와 실행 안내 |
| `automation.md` | 워크플로 자동화 안내 |

기본적으로 `ProfileMemory(vault_path, review)`는 그 파일들을 부트스트랩하고
중복 제거된 안내 줄을 추가합니다. `save=callable`을 넘기면 `system/` 디렉터리나
파일을 만들지 않습니다. 검토된 각 교환은 `ProfileProposal` 객체 튜플로 파싱되어
호출자가 소유한 저장소로 전달됩니다. 싱크 모드 인스턴스는 파일을 소유하지 않으므로
`read_profiles()`를 쓸 수 없습니다.

리뷰어 계약은 `profiles` 객체 하나를 담은 JSON 객체입니다. 프로필 키는 위 표의
것이어야 합니다. 값은 공백 정규화 후 `add` 제안이 되는 레거시 비어 있지 않은
문자열이거나, `[{"action":"replace","old_text":"old","content":"new"}]` 같은
순서 있는 제안 목록일 수 있습니다. 작업은 `add`, `replace`, `remove`이며,
잘못된 JSON, 알 수 없는 키/작업, 문자열이 아닌 필드, 필수 텍스트 누락은
`flush()`에서 `ProfileReviewError`를 일으킵니다. `close()`는 새 제출을 막고
워커를 해제합니다. 컨텍스트 매니저는 자동으로 flush하고 닫습니다. 오프라인
엔드투엔드 예제는 `python examples/automatic_profiles.py`를 실행하세요.

## API 목록

```python
from birkin_mnemosyne import (
    Mnemosyne,          # 기계적 인덱스/순위 엔진
    MemoryIndex,        # 옵트인 항상 로드 메모리 INDEX
    StartupReader,      # 검증된 호스트 시작 읽기, 태스크 결합 완전 읽기 포함
    HandoffStore, HandoffScope, HandoffFields,  # 불변 범위별 세션 체크포인트
    VaultMemory,        # write_note / rezone / digest 편의 래퍼
    MemoryStore, FileStore, SqliteStore, ReadOnlySqliteStore, Source, migrate,  # 저장소 인터페이스
    ProfileMemory,      # 백그라운드 검토 역할 프로필 영속화
    ProfileReviewError, # 잘못된 리뷰어 출력
    run_curation_pass,  # 안전한 큐레이션 드라이버
    evaluate_plan,      # 구조화 계획 게이트(기본 드라이 런)
    get_completer,      # 공급자 레지스트리(claude|codex|api|gemini|local)
    validate_clamp,     # 적용 없이 계획을 검사하고 싶을 때의 게이트
    build_plan_prompt, extract_plan, mechanical_catalog,
    mechanical_observation_catalog,  # 관찰용 원시 노트 범위 제한 카탈로그
    build_observation_prompt,        # 신뢰할 수 없는 데이터 프레이밍, 범위 제한 프롬프트
    parse_observation_plan, validate_observation_plan,
    evaluate_observation_plan,       # 결정적 게이트, 기본 드라이 런
    generate_observation_plan,       # 선택적 외부 complete(prompt) 연결
    undo_observation_transaction,    # 생성한 관찰의 검증된 제거
    ObservationOutcome, ObservationError,
    slug, tokenize, bm25_scores,
    KibitzerAdapter,    # Kibitzer 형태 회상; 키가 있으면 recall()이 재정렬
    RecallResult,       # recall() 후보와 선택 방식·대체 이유
    opengateway_decider, translate_views, RerankError,  # 호스팅 재정렬 구성 요소
    entity_cards, render_entity_cards, render_cards,  # 결정적 peer 카드
    matching_entities, discover_entities,  # 태스크 한정 선택과 탐색
)
```

주요 `Mnemosyne` 메서드: `refresh()`,
`search(query, limit=8, zone=None, expansions=None, labels=None, temporal=False, time_anchor=None, created_after=None, created_before=None, updated_after=None, updated_before=None, include_superseded=False, graph=False)`, `related(slug)`,
`record_access(slug)`, `stale()`, `rezone(slug, zone)`, `zone_priorities()`,
`stats()`.

## SQLite 저장소(선택)

볼트는 기억을 보관하는 한 가지 방법이에요. `birkin_mnemosyne.store`는 다섯
가지 기억 작업을 하나의 인터페이스 `MemoryStore` 뒤에 두고, 저장소 두 개를
제공해요.

- `FileStore(vault)`: 아래에서 설명하는 볼트예요. 기존 호출
  (`VaultMemory.write_note`, `Mnemosyne.search`, 보관 게이트,
  `Mnemosyne.stats`)로 써요.
- `SqliteStore(path)`: 같은 노트를 SQLite 파일 하나에 보관해요. 표준
  라이브러리만 써요(`sqlite3`, WAL 저널, full sync).

```python
from birkin_mnemosyne import SqliteStore, Source, migrate

src = Source(run="run-42", person="person:ana", scope="org")
with SqliteStore("org/memory.db") as store:
    saved = store.remember("Ingress DNS", "external-dns writes the records.",
                           source=src)
    old = store.remember("Old ingress", "Replaced in May.", source=src)
    store.correct(saved.key, "external-dns with Cloudflare.", source=src)
    hits = store.recall("ingress dns")          # Mnemosyne.search와 같은 결과
    store.forget(old.key, source=src)           # 게이트를 거쳐 보관, 거절되면 False
    store.stats()
    store.outbox(after=0)                       # 커밋 순서대로 쌓인 사실

report = migrate("my_vault", "org/vault.db")    # 새 파일에 저장, 볼트는 그대로
```

두 저장소는 같은 노트 바이트를 쓰고 같은 엔진으로 순위를 매겨서, 같은 기억이면
같은 답을 내요. 검색 벤치마크의 고정 질문 세트(질문 1,440개)에서 직접 채운
SQLite 저장소와 볼트에서 옮긴 SQLite 저장소 모두 볼트와 같은 노트를 같은
순서, 같은 점수로 돌려줘요.

- **출처.** 모든 기억 행에는 `source_run`, `source_person`, `scope`,
  `created_ms`가 있어요. 완전한 `Source` 없이 `remember`, `correct`,
  `forget`을 부르면 `SourceMissing`(`E_SOURCE_MISSING`)이 나고 아무것도
  저장되지 않아요. 볼트에서는 출처가 노트의 `sources` 목록 항목으로 남아요.
  삭제할 때는 항목이 추가되지 않아요.
- **테이블.** `memories`(노트 바이트와 인덱스 항목), `terms`, `uses`와
  `zone_uses`(사용 기록), `sources`, `outbox`.
- **아웃박스.** 저장, 수정, 삭제마다 사실 하나(키, 버전, 존, 출처, 노트의
  SHA-256, 본문은 넣지 않아요)를 변경과 같은 트랜잭션에 쌓아요. 읽는 쪽은
  `seq`로 따라가요.
- **쓰는 쪽은 하나.** 열린 `SqliteStore`는 `<파일>-lock`을 잡아요. 같은
  프로세스든 다른 프로세스든 두 번째로 열면 `StoreLocked`
  (`E_STORE_LOCKED`)가 나요. 읽기만 하는 쪽은 `sqlite3`로 읽기 전용으로 열
  수 있어요. 쓰는 중에 프로세스가 죽어도 마지막으로 커밋된 상태가 남아요.
- **이전.** `migrate(files_dir, sqlite_path)`는 모든 노트와 그 용어, 사용
  기록, 출처, 존 사용 기록을 볼트 인덱스 순서대로 한 트랜잭션에 옮겨요.
  출처가 없는 노트는 `default_source=`를 주지 않으면 `report.refused`에
  남아요. 옮긴 기억마다 `"via": "migrate"`가 붙은 사실 하나를 쌓아요. 읽을 수
  없는 노트가 있으면 이전을 멈춰요. 볼트에 쓰는 다른 프로그램은 먼저 멈춰 주세요. INDEX 라우트와 handoff는 볼트에 남아요.

### 터미널의 SQLite 저장소 명령 (Unreleased)

이제 `mnemosyne store` 명령으로 SQLite 저장소를 터미널에서 다룰 수 있어요.
`migrate`는 새 SQLite 파일을 쓰고, `stats`, `outbox`, `search`는 읽기만 해요.

```bash
mnemosyne store migrate my_vault org/memory.db
# 출처가 없는 노트까지 옮기려면:
mnemosyne store migrate my_vault org/memory-all.db --default-source run-42:person:ana:org
mnemosyne store stats org/memory.db
mnemosyne store outbox org/memory.db --after 0 --limit 100
mnemosyne store search org/memory.db "ingress dns" --limit 8
```

`migrate`는 `migrate(Path(VAULT), Path(DATABASE), default_source=...)`를 바로
호출해요(미리보기 플래그는 없어요). `MigrationReport` 필드와 확인된(절대 경로)
목적지 경로를 JSON 객체 하나로 출력해요:

```json
{"memories": 2, "terms": 23, "uses": 1, "zones": 1, "sources": 1,
 "facts": 2, "refused": [], "database": "/absolute/path/org/memory.db"}
```

볼트는 바뀌지 않아요. 출처 항목이 없는 노트는 볼트에 남고 `refused`에
나열돼요. 이때도 보고서는 출력되고, 하나라도 거절되면 종료 코드 1, 아니면
0이에요. `--default-source RUN:PERSON:SCOPE`는 그런 노트에만 출처를 줘요.
콜론으로 나눈 첫 필드는 `RUN`, 마지막 필드는 `SCOPE`, 그 사이 전부는
`PERSON`이에요(`person:ana`도 한 필드). 세 필드는 모두 비어 있으면 안 되고
`RUN`과 `SCOPE`에는 콜론을 넣을 수 없어요. 볼트가 없거나(`no vault at ...`),
`--default-source`가 잘못됐거나, 목적지에 이미 기억이 있거나
(`E_STORE_NOT_EMPTY`), 다른 작성자가 열려 있거나(`E_STORE_LOCKED`),
목적지가 볼트 안에 있거나, 다른 프로그램의 데이터베이스이거나,
목적지를 읽을 수 없으면 stderr에 분명한 메시지를 쓰고 종료 코드 2로 끝나요.
기억이 없는 초기화된 저장소에는 이전할 수 있고, 이미 기억이 있는 저장소는
내용을 바꾸지 않고 거절해요.

`stats`는 `SqliteStore.stats()`와 같은 개수를 출력해요:

```json
{"notes": 2, "zones": 2, "terms": 23, "stale": 0}
```

`outbox`는 커밋된 사실을 `seq` 순서대로 JSON 배열로 출력해요. 기본값은
`--after 0 --limit 100`이에요. `--after`는 0 이상, `--limit`은 1 이상이어야
해요. 각 항목에는 `seq`, `kind`, `key`, `at_ms`, `fact`가 있고, `fact`는
저장된 JSON 객체예요(예: `version`, `zone`, `source_run`, `source_person`,
`scope`, `sha256`, 이전한 경우 `"via": "migrate"`):

```json
[{"seq": 1, "kind": "remember", "key": "ingress-dns", "at_ms": 1798140494383,
  "fact": {"kind": "remember", "key": "ingress-dns", "at_ms": 1798140494383,
           "version": 1, "zone": "devops", "source_run": "run-42",
           "source_person": "person:ana", "scope": "org",
           "created_ms": 1798140492728, "via": "migrate", "sha256": "<64 hex>"}}]
```

`search`는 읽기 전용 어휘 회상이고 `--limit`은 1~50(기본 8)이며, MCP
`memory_search`와 같은 `results` 필드를 돌려줘요:

```json
{"results": [{"slug": "ingress-dns", "title": "Ingress DNS", "zone": "devops",
              "type": "topic", "polarity": "positive", "updated": "2026-12-24",
              "labels": ["date:2026-12-24", "type:topic", "zone:devops"],
              "snippet": "nginx ingress resolves service DNS.",
              "related": []}]}
```

스니펫은 저장된 노트 본문과 질의 용어에서 만들어요. 다른 터미널 읽기처럼
`store search`는 사용 기록을 남기지 않아요. CLI는 질의와 limit만 노출해요.
`--zone`, `--include-archive`, 레이블, 질의 확장, 그리고 `include_superseded`
(각 저장 노트의 frontmatter에서 상태를 읽음)는 라이브러리의 `SqliteStore.recall`
또는 `ReadOnlySqliteStore.recall`에서 쓸 수 있어요.
저장소의 의미 검색은 구현되지 않았어요.

`stats`, `outbox`, `search`는 기존에 초기화된 데이터베이스를
`ReadOnlySqliteStore`로 SQLite `mode=ro`로 열어요. 깨끗하게 닫힌 저장소는
`immutable=1`로 읽어서 `-wal`/`-shm` 파일을 새로 만들지 않고, 열려 있는
작성자가 있으면 이미 있는 WAL을 따라가요. `<file>-lock`을 잡지 않고
데이터베이스나 스키마를 만들지 않으며, `SqliteStore` 작성자가 열려 있어도
`StoreLocked`가 나지 않아요. 데이터베이스가 없거나(`store not found`), 빈
파일이거나 다른 형식의 파일이거나(`not an initialized Mnemosyne store`),
파일이 깨졌거나 스키마 버전이 다르면 stderr에 분명한 메시지를 쓰고 종료
코드 2로 끝나요. 없는 경로를 만들어 내지는 않아요.

**이번 범위.** SQLite 저장소는 이 `store` 명령들과 라이브러리 API
(`SqliteStore`, `ReadOnlySqliteStore`, `migrate`)로만 닿을 수 있어요. MCP
도구, Hermes 제공자, 나머지 볼트 CLI 명령(`search`/`list`/`show`/`doctor`
등), INDEX, handoff, 시작 읽기, 의미 검색은 아직 볼트 전용이고 SQLite
저장소에 연결되지 않았어요. `store migrate` 말고 SQLite 저장소에 쓰는 기능은
아직 라이브러리에서만 쓸 수 있고, 전역 `--store` 옵션은 없어요. 기존
`mnemosyne search`, MCP `memory_search`, Hermes 도구는 예전처럼 Markdown
볼트만 읽어요.

선택 사항인 의미 검색은 이 인터페이스에 들어 있지 않아요. 두 저장소 모두
표준 라이브러리 코어로 순위를 매겨요.

## 볼트 레이아웃과 설정

노트는 슬러그 이름의 Markdown 파일이며 YAML 프론트매터와 `[[wikilinks]]`를
씁니다. 영역은 전체 상대 디렉터리 경로이고, 볼트 루트가 인박스입니다.

```text
my_vault/
  inbox-note.md
  devops/
    ingress-dns.md
  people/
  projects/
    Active Work/
      roadmap.md
  identity/
  knowledge/
  journal/
  system/                       # ProfileMemory가 소유하는 역할 파일
  _archive/                     # 소프트 삭제된 노트
    projects/Active Work/       # 보관 시 원래 부모 경로 유지
  .mnemosyne-memory-index/       # 옵트인; index.json 라우팅과 상주 맥락 맵
  .mnemosyne-handoffs/           # 불변 범위별 기록·요약·아카이브·활성화 설정
  .mnemosyne-index.json.z        # 다시 만들 수 있는 압축 인덱스 캐시
  .mnemosyne-dynamics.json       # 영속 사용 상태
  .mnemosyne-vectors.npz         # 다시 만들 수 있는 의미 벡터 캐시
  .mnemosyne-reviews/            # 리뷰 실행 취소 저널(<transaction-id>.json)
  .mnemosyne-mcp.lock            # 프로세스 간 쓰기 잠금
```

탐색은 기본적으로 재귀적입니다. 숨김 파일·디렉터리(`.git`, `.obsidian` 포함),
`node_modules`, `__pycache__`, 심볼릭 링크와 Windows 리파스 포인트는 따라가지
않습니다. 파일명에서 확장자를 뺀 이름을 계속 노트 키로 사용합니다. 같은 키가
여러 경로에 있으면 수정 시간이 최신인 파일을 선택하고 충돌 경고를 남깁니다.
시간이 같으면 POSIX 상대 경로의 사전순 첫 파일을 선택합니다. INDEX 라우트는
키가 아니라 정확한 경로를 유지합니다.

예를 들어 `zone="projects/Active Work"`는 쓰기와 영역별 검색에서 전체 부모
경로를 지정합니다. 중첩 경로나 사람이 붙인 이름은 표기를 유지하고, 기존의
단순 이름은 계속 정규화합니다(`"Projects"` → `"projects"`). 절대 경로,
드라이브·UNC, 상위 경로 이동, 역슬래시와 숨김·캐시 경로는 거부됩니다.
Windows에서 허용되지 않는 파일명 문자와 구성 요소 끝의 점·공백도 거부됩니다.
쓰기·이동·저널 작업은 연결된 대상 파일이나 부모 폴더도 거부합니다.
Windows 리파스 포인트도 같은 규칙을 따릅니다.

`projects/Active Work/roadmap.md`를 보관하면
`_archive/projects/Active Work/roadmap.md`로 이동합니다. 어느 깊이에 있든
`_archive` 구성 요소는 대소문자와 관계없이 활성 보기에서 제외되며,
`zone="_archive"`로 보관 트리를 검색합니다. MCP `memory_restore`의 기본
목적지는 계속 인박스입니다. 중첩 부모를 고르려면
`zone="projects/Active Work"`를 지정하세요. 저널 되돌리기는 원래 경로와
바이트를 복원하며, 실행 후 파일이 바뀌었다면 거부합니다.

인덱스 캐시, 벡터 파일, 잠금 파일은 Mnemosyne 프로세스가 볼트를 쓰는 동안이
아닐 때만 지워도 안전합니다. 캐시는 자동으로 다시 만들어지고(벡터 파일이 없으면
다음 의미 검색이 볼트 전체를 다시 임베딩), 잠금 파일도 다시 생기지만, 다른
프로세스가 잠금 파일을 들고 있을 때 지우면 Linux와 macOS에서 상호 배제가
깨집니다. 잠금 파일과 벡터 파일은 git과 파일 동기화에서 제외하세요. 백업이나
동기화 시 `.mnemosyne-dynamics.json`(사용 이력)과 `.mnemosyne-reviews/`(리뷰
답변 실행 취소에 필요)를 보관하세요.

`VaultMemory({"vault_path": "my_vault"})`가 볼트를 선택합니다. 레거시 `vault`
구성 키도 받아들여지며, 둘 다 없으면 기본값은 `./vault`입니다. `Mnemosyne`은
경로를 직접 받습니다. 쓸 때 `zone=`을 지정해 배치를 고르고, 그렇지 않으면 노트
유형이 영역에 매핑됩니다:

| 노트 유형 | 기본 영역 |
|---|---|
| `person` | `people` |
| `project` | `projects` |
| `preference` | `identity` |
| `fact`, `topic` | `knowledge` |
| `session` | `journal` |

`_archive`는 활성 큐레이션 영역이 아닙니다. 사용 상태를 버리지 않고 캐시를 다시
만들 수 있으며, 레거시 `.mnemosyne-index.json` 캐시는 다음 저장 때 제거됩니다.
한 볼트에 여러 버전의 라이브러리를 섞어 쓰면 캐시를 반복해서 다시 만듭니다.
MCP 경로와 증거 설정은 [MCP 서버 레퍼런스](#mcp-서버claude-code-claude-desktop-codex-cli-cursor)에 있습니다.

## 업스트림 기여

@ashmoonori-afk는 에이전트 하네스와 에이전트 메모리가 한국어를 다루는 방식이 마음에 들지
않아 이 작업을 시작했습니다. 에이전트 팀을 돌려 격차를 조사하고 변경을
테스트한 뒤, 자신의 환경에만 두지 않고 업스트림으로 기여했습니다.
birkin-mnemosyne 검색 작업과 메모리 어댑터의 발견이 아래 프로젝트들의
기여가 되었습니다.

이 표는 `ashmoonori-afk`가 birkin-mnemosyne에서 파생된 **다른 저장소들**에
작성한 기여이며, 소스 링크와 **2026-10-11 KST** 기준 상태를 담고 있습니다.
birkin-mnemosyne 내부 PR과 무관한 하네스 작업은 제외됩니다. 열린 제안은
출시된 개선이 아니며, 승인은 머지를 의미하지 않습니다. 종료된 작업은 명시적으로
표시합니다. 연결된 검색 이득은 합성 벤치마크일 뿐, 실제 대화에 대한 보장이
아닙니다.

| 프로젝트 | 기여 | 상태 | 해당 프로젝트에 어떤 개선인지, 또는 제안 내용 | birkin-mnemosyne 근거와 한국어 관련성 |
|---|---|---|---|---|
| oh-my-openagent | [PR #9209](https://github.com/code-yeongyu/oh-my-openagent/pull/9209) | Merged | 회상이 자동으로 CJK 인지 BM25 또는 하이브리드 순위를 골라 굴절·비분절 쿼리도 부분 문자열 매칭이 놓친 노트를 찾도록 함. 메인테이너 리뷰에서 영어 회상 가드가 추가됨 | 이 PR은 birkin-mnemosyne의 한국어 인지 바이그램 BM25 접근을 명시적으로 인용. 한국어 굴절, 일본어·중국어가 혜택 |
| oh-my-openagent | [PR #9341](https://github.com/code-yeongyu/oh-my-openagent/pull/9341) | Merged | 회상이 한자(한글자)를 하나씩 매칭하고 매칭 발췌를 보여 줘, 중국어·일본어 한자 쿼리가 공유 문자로 노트를 찾도록 함 | birkin-mnemosyne 토크나이저 작업과 벤치마크의 한자 발견을 이식. 한국어 한자도 다루며 일반 한글 동작은 그대로 |
| oh-my-openagent | [PR #9342](https://github.com/code-yeongyu/oh-my-openagent/pull/9342) | Merged | 선택 사항인 가중 동의어·키워드·관련어가 다르게 표현된 노트를 회상이 찾도록 하면서 정확 매칭을 먼저 유지. 기본 꺼짐이고 잘못된 확장은 일반 회상으로 폴백 | birkin-mnemosyne에서 처음 측정된 쿼리 확장을 적용. 한국어 패러프레이즈 이득이 측정됐지만, 확장은 토큰이 들고 일부 혼합 언어 쿼리는 회귀 |
| oh-my-openagent | [PR #9275](https://github.com/code-yeongyu/oh-my-openagent/pull/9275) | Closed; split into #9341 and #9342 | 한자 매칭과 쿼리 확장을 합친 제안이 두 개의 집중된 PR이 되어 각각 머지됨. 이 종료된 PR은 독립 출시되지 않음 | 두 부분 모두 birkin-mnemosyne의 토크나이저·검색 실험에서 파생. 한국어 쿼리 확장 포함 |
| Hermes Agent | [PR #131586](https://github.com/NousResearch/hermes-agent/pull/131586) | Merged | 커뮤니티 카탈로그에 고정된 소스 버전, 로컬 Markdown 저장, Hermes 프로필별 분리 볼트를 갖는 외부 메모리 제공자가 추가됨 | birkin-mnemosyne의 Hermes 어댑터를 카탈로그에 등록. 한국어 전용 코어 변경 없이 다국어 메모리 사용 가능 |
| HOL Guard | [PR #3441](https://github.com/hashgraph-online/hol-guard/pull/3441) | Approved; still open | 처음엔 비활성인 MCP 기여를 제안. 노트 변경에 대한 권한 고지와 리뷰 기본값 포함. Guard 정책 아래 로컬 메모리를 옵트인할 수 있음 | 게시된 birkin-mnemosyne MCP 서버와 실제 도구 권한을 등록. 한국어 전용 Guard 수정이 아님 |
| OpenClaw | [PR #163588](https://github.com/openclaw/openclaw/pull/163588) | Open | Python stdio 번들 안내를 제안. 의존성, Gateway 서비스의 PATH, 영속 데이터, 실제 에이전트 세션 검증을 다룸. 번들 감지가 실행 증거라는 취급을 거부 | birkin-mnemosyne의 Python MCP 번들을 OpenClaw에서 사용하며 파생. 일반 설정 안내이며 새로운 코어 메모리 백엔드나 한국어 전용 수정이 아님 |
| Awesome Agent Memory | [PR #122](https://github.com/TeleAI-UAGI/Awesome-Agent-Memory/pull/122) | Closed; [landed by hand](https://github.com/TeleAI-UAGI/Awesome-Agent-Memory/commit/e5755368c00e4d21289c197e773966b6e6ed28a7) | 메인테이너가 Emerging 프로젝트에 로컬 Markdown 메모리 옵션을 공저자 표기를 유지한 채 추가해, 검색과 범위 제한 큐레이션을 발견하기 쉽게 함 | 수락된 birkin-mnemosyne 목록이 한국어 바이그램을 명시적으로 설명함 |

## 크레딧

[Birkin](https://github.com/ashmoonori-afk/birkin) 개인 에이전트에서 추출했습니다.
CJK 바이그램 BM25 접근은 같은 작가가 쓴 oh-my-openagent의 메모리 회상
[PR #9209](https://github.com/code-yeongyu/oh-my-openagent/pull/9209)에서
채택되었습니다. 어휘 동률 해소와 완전한 어휘 매칭을 먼저 유지하는 것은 그 PR의
리뷰를 따릅니다.

히어로 이미지는 AI가 생성했습니다(ChatGPT 이미지 생성).

로컬 파일 메모리, 메모리 팰리스, BM25, 에빙하우스 망각, 계획 후 실행 안전에는
선행 사례가 있으며, 개별 재료는 새것이 아닙니다. birkin-mnemosyne은 표준
라이브러리 어휘 기반과, 코드로 범위가 제한된 공급자 이식형 계획 전용
큐레이션을 결합합니다. 같은 신화 이름을 공유하는 병행 그래프 메모리 프로젝트와는
관련이 없습니다. Python 패키지는 `birkin_mnemosyne`으로 임포트됩니다.

## 라이선스

MIT. [LICENSE](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/LICENSE)와 [NOTICE](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/NOTICE)를 참고하세요.
