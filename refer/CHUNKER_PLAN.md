# PDF/HWPX Markdown Chunker 계획

## Summary
- `chunker`를 FastAPI 기반 파일 청킹 API로 구현한다.
- 업로드된 `.pdf` 또는 `.hwpx`를 Markdown으로 변환한 뒤, 요청한 방식에 따라 JSON list를 반환한다.
- Markdown 저장 여부는 요청 파라미터로 제어한다.
- 제목 판별은 Markdown `#` 개수가 아니라, `#`로 시작하는 라인의 텍스트 번호 패턴으로 고정 판별한다.

## Public API
- `POST /chunks`
- `multipart/form-data` 입력:
  - `file`: `.pdf` 또는 `.hwpx`
  - `chunking_type`: `overlap | pattern`
  - `save_markdown`: `true | false`, 기본값 `false`
  - `overlap_basis`: `length | page`, 기본값 `length`
  - `chunk_size`: 기본값 `1000`, `overlap_basis=length`일 때 사용
  - `overlap_size`: 기본값 `200`
  - `pattern`: `heading | subheading | sub_subheading`, `chunking_type=pattern`일 때 사용
- 응답은 wrapper 없는 JSON list:
```json
[
  {
    "heading": "",
    "subheading": "",
    "sub_subheading": "",
    "content": "..."
  }
]
```

## Implementation Changes
- Markdown 저장:
  - `save_markdown=false`이면 변환된 Markdown은 메모리/임시 데이터로만 사용한다.
  - `save_markdown=true`이면 `outputs/markdown/{원본파일명}.md`에 저장한다.
  - 동일 파일명이 있을 경우 덮어쓰지 않도록 timestamp 또는 UUID suffix를 붙인다.
  - 응답 형식은 그대로 JSON list만 유지하며, 저장 경로는 반환하지 않는다.
- PDF 변환:
  - `PyMuPDF`로 페이지별 텍스트를 추출한다.
  - 페이지 기준 overlap을 위해 내부 Markdown 데이터는 페이지 경계를 유지한다.
- HWPX 변환:
  - HWPX는 ZIP/XML 구조로 읽고 `Contents/section*.xml`의 문단 텍스트를 추출해 Markdown 문자열로 만든다.
  - HWPX는 원본 페이지 개념이 불안정하므로 `overlap_basis=page` 요청 시 400 에러로 안내하고 `length` 사용을 요구한다.
- Overlap 청킹:
  - `length`: `chunk_size` 글자 단위로 자르고 다음 청크는 이전 청크 끝 `overlap_size=200`자를 포함한다.
  - `page`: PDF 페이지 단위로 자르고 인접 페이지 청크 사이에 `overlap_size=200`자를 포함한다.
  - 결과의 `heading`, `subheading`, `sub_subheading`은 빈 문자열로 둔다.
- Pattern 청킹:
  - Markdown에서 `#`가 1개 이상 붙은 라인만 제목 후보로 본다.
  - `#` 개수는 완전히 무시하고, `#` 제거 후 텍스트 패턴으로 레벨을 판별한다.
  - 대제목: `1. 대제목` 형태
  - 중제목: `1) 중제목` 형태
  - 소제목: `가. 소제목` 형태
  - `pattern=heading`은 대제목 단위, `subheading`은 중제목 단위, `sub_subheading`은 소제목 단위로 가장 세밀하게 청크를 만든다.
  - 매칭되지 않는 `#` 제목 라인은 구조 제목으로 쓰지 않고 일반 content에 포함한다.
- 의존성:
  - `fastapi`
  - `uvicorn`
  - `python-multipart`
  - `pymupdf`
  - 테스트용 `pytest`, `httpx`

## Test Plan
- `.pdf`, `.hwpx`가 아닌 파일 업로드 시 400 에러.
- `save_markdown=false`일 때 md 파일이 생성되지 않는지 검증.
- `save_markdown=true`일 때 `outputs/markdown` 아래에 md 파일이 생성되고 기존 파일을 덮어쓰지 않는지 검증.
- `overlap + length`에서 청크 크기와 200자 overlap이 유지되는지 검증.
- `overlap + page`에서 PDF 페이지별 청크와 페이지 간 overlap 검증.
- HWPX에서 `overlap_basis=page` 요청 시 400 에러 검증.
- `pattern`에서 `#`, `##`, `###` 개수가 랜덤이어도 `1.`, `1)`, `가.` 패턴으로 같은 결과가 나오는지 검증.
- `pattern=heading/subheading/sub_subheading`별로 청크 개수가 기대대로 달라지는지 검증.
- 제목 이전 본문, 빈 문서, 제목은 있지만 본문이 없는 문서도 깨지지 않는지 검증.

## Assumptions
- 최종 응답은 항상 JSON list만 반환한다.
- `save_markdown=true`여도 저장 경로는 응답에 포함하지 않는다.
- 제목 패턴은 고정 규칙으로 시작한다.
- overlap 기본값은 length 기준, `chunk_size=1000`, `overlap_size=200`으로 둔다.
- 결과 필드 중 값이 없는 `heading`, `subheading`, `sub_subheading`은 `null`이 아니라 빈 문자열 `""`로 통일한다.
