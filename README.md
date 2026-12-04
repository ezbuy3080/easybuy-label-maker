# EASYBUY LABEL MAKER

엑셀 상품 정보로 EAN-13 바코드스티커(80×40mm)와 상품택(35×70mm)을 만들어 EPS·PDF·SVG·PNG로 저장하는 Windows 프로그램입니다.

## 실행 (개발 환경)
```
pip install -r requirements.txt
python run_app.py
```
명령줄: `python -m labelmaker check 상품정보.xls`, `python -m labelmaker generate 상품정보.xls -o 결과폴더`

## 화면 순서
1. **데이터 불러오기·매칭**: 엑셀을 열면 열 연결을 자동으로 잡습니다. 모든 값은 표에서 두 번 클릭해 고칠 수 있고, 고친 칸은 파란색으로 표시됩니다. 가격처럼 여러 상품에 같은 값을 넣을 때는 상품을 체크한 뒤 "체크한 항목 일괄 수정"을 씁니다.
2. **디자인 편집**: 요소를 끌어 옮기거나 오른쪽 속성 칸에 mm·pt 값을 직접 넣습니다. 기본 템플릿은 덮어쓸 수 없고 "다른 이름으로 저장"으로 복제합니다.
3. **일괄 생성**: 형식과 대상을 고르고 생성합니다. 오류가 있는 상품은 출력하지 않고 보고서(매칭결과/매칭_오류_보고서.xlsx)에 이유를 남깁니다.

## 구조
- `labelmaker/barcode/ean13.py` 표준 바코드 엔진(템플릿과 분리, 자동 보정 없음)
- `labelmaker/data/` 엑셀 읽기, 열 연결, 검증
- `labelmaker/layout/` 템플릿, 레이아웃 엔진(텍스트 윤곽선화, 넘침·겹침 검사)
- `labelmaker/render/` 출력(미리보기와 같은 도형 목록 사용)
- `labelmaker/verify/` 재판독 검증
- `labelmaker/gui/` 화면



## 테스트
`python -m pytest -q`

## 라이선스
`docs/LICENSES.md` 참고. Ghostscript(AGPL)는 동봉하지 않으며, 설치되어 있으면 EPS 재판독에 사용합니다.
