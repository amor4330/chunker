## HWP/HWPX/PDF 마크다운 청커

HWP, HWPX, PDF 파일을 받아 마크다운으로 변환하고 청크를 JSON 리스트로 반환하는
FastAPI 서비스입니다.

변환은 단순 텍스트 추출에 그치지 않고 **문서 구조를 보존**합니다. 표는 병합셀
(`rowspan`/`colspan`)과 이미지를 유지하며, 모든 포맷이 하나의 공통 직렬화 경로를
거쳐 출력이 일관됩니다.

### 아키텍처

```
detect.py      매직바이트 + 구조 감지 (%PDF / PK+section*.xml / OLE)
serialize.py   공통 IR (Paragraph / Table / Cell / Image) -> 단일 마크다운 직렬화기
hwpx_md.py     zipfile + lxml: <tbl>/<tr>/<tc>/<cellSpan>/<cellAddr> -> IR + BinData 이미지
hwp_md.py      pyhwp 이벤트 직접 순회 -> IR (실패 시 hwp5html XSLT로 폴백)
pdf_md.py      pymupdf4llm + 텍스트 품질신호(needs_ocr) + 이미지 추출
splitting.py   표 인식 · 크기 제한 분할기 (length 청킹과 pattern 2차분할 공용)
chunking.py    overlap(length / page) · pattern 청킹 + 이미지 메타 부착
app.py         POST /chunks
```

직렬화 정책(한 곳, `serialize.py`):

- 단순 표(병합셀 없음) → GFM 파이프 표
- `rowspan > 1` / `colspan > 1`(또는 중첩표) → HTML `<table>`
  (`rowspan="1"`/`colspan="1"`은 생략, 첫 행 `<th>`, 셀 줄바꿈 `<br>`)
- 이미지 → `![image](src)`, 표 뒤에는 빈 줄 2개

### 실행

```bash
uv run uvicorn chunker.app:app --reload
```

### API

`POST /chunks`, `multipart/form-data`:

- `file`: `.hwp`, `.hwpx`, `.pdf` (확장자가 아니라 바이트로 포맷 감지)
- `chunking_type`: `overlap`, `pattern`
- `save_markdown`: `true` / `false`, 기본값 `false`
- `overlap_basis`: `length` 또는 `page`, 기본값 `length` (`page`는 PDF 전용)
- `chunk_size`: 기본값 `1000` (overlap + length)
- `overlap_size`: 기본값 `200`
- `max_chunk_size`: 선택값. `pattern` 청크가 이 값을 넘으면 같은
  제목 메타데이터를 유지한 채 여러 청크로 2차 분할합니다.
- `size_unit`: `chars`(기본), `tokens`(무의존 한글 인식 추정), `tiktoken`(정확,
  선택 의존성 `tokens` 필요). `chunk_size` / `max_chunk_size`의 단위를 정합니다.

패턴 청킹 제목 검출:

- `heading_preset`: 제목 체계 프리셋(선택). 레벨별 기본 규칙을 한 번에 지정합니다:
  - `korean_outline`(기본) — `1.` / `1)` / `가.`
  - `decimal` — `1.` / `1.1.` / `1.1.1.` (제안서·보고서)
  - `korean_law` — `제N장` / `제N절` / `제N조` + `부칙`/`[별표]`/`[별지]`/`[서식]` (조·첨부 단위 청크, 제목+본문 한 줄 inline)
  - `korean_law_chapter` — `제N장`만 (장 단위 큰 청크)
- `heading_pattern` / `subheading_pattern` / `sub_subheading_pattern`: 프리셋(또는
  기본값) 위에 레벨별로 덮어쓰는 정규식(선택). 미지정 시 프리셋/기본값을 유지합니다.
  제목 텍스트(`#`와 양끝 백틱/볼드 제거 후)에 start-anchored로 매칭하며
  heading→subheading→sub_subheading 순으로 판별하므로 패턴은 상호 배타적이어야
  합니다. 잘못된 정규식은 400을 반환합니다. 특정 레벨을 **비활성화**하려면 `none`
  (또는 `off` / `-`)을 넘기세요 — HTTP가 빈 값을 "미전송"으로 처리해서 빈 문자열로는
  끌 수 없습니다.
- `max_heading_len`: 선택. **`#` 마커가 없는** 라인(HWP/HWPX는 변환기가 제목 마커를
  안 만듦)에 대한 best-effort 제목 검출을 켭니다 — 패턴에 맞고 이 길이 이하인 라인을
  제목으로 인정. 미지정(기본)이면 `#` 붙은 라인만 제목 후보입니다.

응답은 항상 JSON 리스트입니다. 표는 절대 중간에서 잘리지 않으며, 청크에 이미지
참조가 있으면 `images`에 저장된 파일 메타데이터가 담깁니다:

```json
[
  {
    "file_name": "report.pdf",
    "title": "",
    "sub_title": "",
    "third_title": "",
    "content": "...![image](BIN0003.bmp)...",
    "images": [
      {"src": "BIN0003.bmp", "path": "outputs/images/doc_ab12cd/BIN0003.bmp", "media_type": "image/bmp"}
    ]
  }
]
```

`file_name`은 업로드한 파일명입니다. `title` / `sub_title` / `third_title`은 각각
heading / subheading / sub-subheading 레벨이며(오버라이드 파라미터는 레벨 이름을
유지: `heading_pattern` / `subheading_pattern` / `sub_subheading_pattern`),
이미지는 항상 추출되어 `outputs/images/{문서}_{id}/` 아래에 저장됩니다. 각 청크의
`images`에는 해당 content가 참조하는 이미지만 나열됩니다(없으면 `[]`).

`pattern` 청킹은 마크다운 `#` 개수를 무시하고 **제목 텍스트**로 레벨을 판별하며, 각
청크는 자신의 `title` / `sub_title` / `third_title` 계층을 모두 담습니다. 별도
깊이 선택자는 없고, 청크 경계는 **활성화된 최하위 레벨**입니다. 더 큰 청크를 원하면
하위 레벨을 끄세요 —

- `sub_subheading_pattern=none` → subheading 단위로 분할
- `subheading_pattern=none` + `sub_subheading_pattern=none` → heading 단위로 분할

기본 체계(`korean_outline`) — 번호를 응답 필드로 매핑:

- `1. 대제목` → `title`
- `1) 중제목` → `sub_title`
- `가. 소제목` → `third_title`

다른 번호 체계는 `heading_preset`(예: 십진식 `1./1.1./1.1.1.`은 `decimal`)을 쓰거나
레벨별로 직접 오버라이드하면 됩니다. 활성화된 패턴 어디에도 안 맞는 제목 라인은
`content`에 그대로 둡니다.

**법령·규정**(`heading_preset=korean_law`): 조 헤더와 본문이 한 줄에 붙습니다
(`제17조(목적) 본문…`) — 제목은 닫는 괄호까지로 잡고 나머지는 본문에 남깁니다.
문서 끝의 `부칙`, `[별표 N]`, `[별지 제N호서식]`, `[서식 N]` 제목도 별도 청크
경계로 처리해 마지막 조문에 첨부 자료가 붙지 않게 합니다.
`korean_law_chapter`는 장(章) 단위로 청크를 만듭니다.

**포맷 주의.** PDF는 pymupdf4llm이 폰트/구조로 `#` 제목을 달아줘서 패턴 청킹이
신뢰할 만합니다. HWP/HWPX 변환기는 `#` 없이 평문 문단만 내보내므로 제목 검출에
`max_heading_len`이 필요하고 **best-effort**입니다 — 조밀한 문서에선 번호 제목과
번호 본문 조항이 텍스트로 구분되지 않아 일부 오탐은 불가피합니다. 더 엄격한
`heading_pattern`(예: `2026.` 같은 연도를 빼려면 `^\d{1,2}\.\s`)과 작은
`max_heading_len`을 함께 쓰면 줄일 수 있습니다.

### 청킹 동작

- **overlap + length**: `chunk_size` 단위로 자르되 다음 청크에 이전 `overlap_size`만큼
  겹칩니다. `<table>` 블록과 파이프 표는 **원자 단위**로 다뤄 경계에서 쪼개지지
  않습니다. 표 하나가 상한을 넘으면 행 경계로 나누고 헤더를 반복합니다.
- **overlap + page**: PDF 페이지 단위로 자르고 인접 페이지 사이에 `overlap_size`만큼
  겹칩니다(PDF 전용).
- **pattern**: 제목 패턴 단위로 청크를 만들고, `max_chunk_size` 지정 시 과대 섹션을
  표 인식 분할기로 2차 분할하면서 제목 메타를 복제합니다.

### 테스트

```bash
uv run pytest
```

### HWP 변환

HWP는 `pyhwp`의 모델 이벤트(`Hwp5File.events()`)를 직접 순회해 공통 IR로 만듭니다 —
런타임을 지배하던 `hwp5html` XSLT/XHTML 파이프라인을 건너뜁니다. 2.4MB 제안요청서형
`.hwp`(표 수백 개, 병합셀, 이미지) 기준 **약 697초 → 약 2초**로 단축되었고 출력은
동일합니다. 이벤트 순회가 실패하면 자동으로 느린 `hwp5html` 경로로 폴백합니다.

### 의존성

- 코어: `fastapi`, `uvicorn`, `python-multipart`, `pymupdf`, `pymupdf4llm`, `lxml`,
  `pyhwp`, `six`
- 선택:
  - `tiktoken` (`size_unit=tiktoken`용) — `uv sync --extra tokens`.
    같은 `size_fn` 인터페이스로 tokendagger 등 다른 토크나이저도 교체 가능합니다.

### 한계

- `overlap_basis=page`의 겹침 꼬리(tail)는 아직 표 인식이 아닙니다(페이지 본문은
  보존되며, 이어붙이는 꼬리 부분만 표를 자를 수 있음). `length`와 `pattern`은 완전히
  표 인식입니다.
- 범위 밖(`doc2md-chunker` 스킬 기준): 손상 파일 복구, 암호화 HWP, HWP3/Johab,
  서식 보존 라운드트립, LibreOffice가 필요한 경로.
