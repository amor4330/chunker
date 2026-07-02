## 1. 목표

한글 문서(`.hwp` / `.hwpx` / `.pdf`)를 **마크다운**으로 변환하는 Python 파이프라인.
기존 라이브러리를 최대한 재사용하고, **마크다운 직렬화 정책**만 후처리로 이식한다.

## 2. 핵심 인사이트 (가장 중요)

세 포맷 모두 **병합셀 등 핵심 데이터는 기존 라이브러리/원본이 정확히 보유**하고 있다.
부족한 것은 오직 **마크다운 직렬화 단계**다. 예: python-hwpx의 `export_markdown()`은
표를 파이프 테이블로만 내보내며 병합셀(colspan/rowspan)을 전부 버린다.

→ **일관된 직렬화 정책**:
   병합셀이 있는 표는 HTML `<table>`을 마크다운에 그대로 임베드한다.
   이 정책은 순수 후처리라 어느 언어로든 이식 가능.
   
### 마크다운 직렬화 규약
```
<table>                                        # 속성 없음
<tr><th rowspan="3">담당</th><th>부서</th>...</tr>   # 첫 행 셀은 <th>
<tr><td rowspan="2">디지털정보처</td>...</tr>          # rowspan/colspan은 >1 일 때만 표기
</table>
                                               # 표 뒤 빈 줄 2개
![image](image_001.bmp)                        # 이미지
```
- 셀 내 줄바꿈 = `<br>`, 탭은 그대로 유지
- 병합 없는 단순표는 파이프 테이블 `| a | b |` + `| --- | --- |`
- 병합셀 있는 표만 HTML `<table>` 임베드

## 3. 포맷별 구현 방법 (검증된 코드 포함)

### 3-1. HWPX (가장 쉬움 — 표준 라이브러리만으로 100%)
`python-hwpx`의 export_markdown은 병합셀을 버리므로 쓰지 말 것.
대신 ZIP 안 `Contents/section*.xml`의 `<hp:cellSpan colSpan rowSpan>`을 직접 읽는다.

```python
import zipfile, re
z = zipfile.ZipFile(path)
names = [n for n in z.namelist() if 'section' in n.lower() and n.endswith('.xml')]
xml = b''.join(z.read(n) for n in names).decode('utf-8')
spans = re.findall(r'cellSpan[^>]*colSpan="(\d+)"[^>]*rowSpan="(\d+)"', xml)
```
실제 구현은 lxml로 `<hp:tbl>` → `<hp:tr>` → `<hp:tc>`(셀) 트리를 순회하며
각 tc의 `<hp:cellSpan>`(colSpan/rowSpan)과 `<hp:cellAddr>`(colAddr/rowAddr) 읽어
IR(표 그리드)로 만든 뒤 §3 규약으로 직렬화. 이미지는 `BinData/`와 `binaryItemIDRef`로 추출.
- 네임스페이스: HWPX는 `hp:`, `hc:` 등 prefix 사용 → lxml에서 `{*}tc` 와일드카드 권장.
- python-hwpx의 `get_table_map()`은 병합셀을 "펼쳐서"(텍스트 복제) 주므로 병합 복원엔 부적합.

### 3-2. HWP (pyhwp hwp5html → 후처리)
`hwp5txt`/`gethwp`는 표를 버리므로 금지. **반드시 `hwp5html`** 경로.
hwp5html이 표를 `<table>` + rowspan/colspan + 텍스트로 정확히 출력함.

설치: `pip install pyhwp six` (six 누락 시 import 에러 발생함)
CLI: `hwp5html --output <dir> <file.hwp>` → `<dir>/index.xhtml` 생성 (디버그 로그 폭증 → logging 레벨로 끌 것)

후처리 PoC (검증 완료, 97~98% 일치). 아래는 표 직렬화 핵심 — 전체는 이 로직 기반으로 확장:
```python
from lxml import etree
import re

def serialize_table(tbl):
    def rows_of(t):
        rows = list(t.findall('tr'))
        for tb in t.findall('tbody'): rows += tb.findall('tr')
        return rows
    def cells_of(tr): return [c for c in tr if c.tag in ('td','th')]
    def cell_text(c):               # 셀 내 p들을 <br>로 조인
        return '<br>'.join(x for x in
            (re.sub(r'[\r​]','',''.join(p.itertext())).strip() for p in c.findall('p')) if x)
    grid, has_span = [], False
    for tr in rows_of(tbl):
        row = []
        for c in cells_of(tr):
            rs, cs = int(c.get('rowspan','1')), int(c.get('colspan','1'))
            if rs>1 or cs>1: has_span = True
            row.append((c, rs, cs))
        grid.append(row)
    if has_span:                    # 정책: 병합 있으면 HTML 임베드
        out = ['<table>']
        for ri, row in enumerate(grid):
            tag = 'th' if ri==0 else 'td'
            cells = []
            for c, rs, cs in row:
                attr = (f' rowspan="{rs}"' if rs>1 else '') + (f' colspan="{cs}"' if cs>1 else '')
                cells.append(f'<{tag}{attr}>{cell_text(c)}</{tag}>')
            out.append('<tr>' + ''.join(cells) + '</tr>')
        out.append('</table>')
        return '\n'.join(out)
    # else: 파이프 테이블로 (생략 — cell_text의 <br>를 공백 치환)
```

**PoC에서 남은 3대 갭 (구현 시 해결):**
1. **표내 이미지 누락** — 문서 순회가 `<table>`에서 자식 탐색을 멈춰 표 안 `<img>` 6/7개 누락.
   hwp5html 원본엔 img 7개 다 있음 → 표 직렬화 시 셀 내 `<img>`도 수집하도록 수정.
2. **중첩표 평탄화** — 셀 안 nested `<table>`을 텍스트로 flatten 중 → HTML 보존.
3. **표 분류 기준** — 단순표를 과도하게 파이프화

### 3-3. PDF (pymupdf4llm)
```python
import pymupdf4llm
md = pymupdf4llm.to_markdown(path)   # 한글 텍스트·헤딩 깔끔, PUA 깨짐 없음
```
- 검증: pymupdf4llm len 5725 / heading 16 vs kordoc 5228 / heading 11 — 본문 동등.
- kordoc은 품질신호(`needsOcr`, `hangulRatio`, `puaRatio`, `controlCharRatio`)를 제공.
  → 직접 계산 가능: 한글 음절(0xAC00–0xD7A3) 비율, PUA(0xE000–0xF8FF) 비율,
    제어문자 비율, 페이지당 문자수. 임계값(문자<20→스캔, PUA>0.2→폰트매핑실패)로 needsOcr 판정.
- 표가 있는 PDF는 추가 검증 필요 → `camelot`(선 기반) / `pdfplumber` 병행.
- 스캔본 OCR은 PaddleOCR(한글 최우수), 수식은 pix2text(kordoc과 동일 모델) — 필요 시 후속.

## 4. 제안 아키텍처
```
study/doc-py/
  detect.py      # 매직바이트로 판별: OLE(D0CF11E0)=hwp, ZIP(PK)=hwpx, %PDF=pdf
  serialize.py   # 공통 IR(표/문단/이미지) → §3 규약 마크다운 (3포맷 공유, 단일 출력 경로)
  hwp_md.py      # pyhwp hwp5html(모듈 API) → HTML 파싱 → IR
  hwpx_md.py     # zipfile + lxml: <tbl>/<tc>/<cellSpan> → IR
  pdf_md.py      # pymupdf4llm + 품질신호 계산
  compare.py     # kordoc CLI 출력과 6지표 정량 diff (회귀 검증)
```
세 어댑터가 **동일 IR**로 수렴 → serialize.py 단일 경로 → 출력 일관성(kordoc 구조와 동일).

## 6. 범위 밖 / 주의
- 손상파일 FAT 복구, 암호화 HWP, HWP3(Johab) — 보유 샘플로 검증 불가, 별도 대응.
- **서식보존 라운드트립**(patchHwpx/patchHwp): 원본 바이트 보존 편집 → 어떤 Python 라이브러리도 미제공, 별개 과제.
- HWPX 표 분류/단순표 경계, PDF 표 추출은 표 있는 샘플로 추가 검증 필요.

## 7. 환경 (검증 시 셋업)
```bash
pip install pyhwp six gethwp olefile python-hwpx pymupdf4llm beautifulsoup4 lxml
- LibreOffice 없음 → hwp↔타포맷 변환 불가, 포맷별 독립 샘플로 검증.