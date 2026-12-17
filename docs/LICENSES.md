# 외부 라이브러리 및 라이선스

| 구성요소 | 용도 | 라이선스 | 배포 시 유의점 |
|---|---|---|---|
| Python | 실행 환경 | PSF | 실행 파일에 포함 가능 |
| PySide6 (Qt for Python) | 화면, 미리보기, PNG | LGPL v3 | 동적 링크(PyInstaller 기본 방식)로 포함, 라이선스 고지 |
| xlrd | XLS 읽기 | BSD | |
| openpyxl | XLSX 읽기, 보고서 | MIT | |
| fontTools | 글꼴 윤곽선 변환 | MIT | |
| ReportLab (오픈소스판) | PDF 출력 | BSD | |
| zxing-cpp | 바코드 재판독 | Apache 2.0 | |
| pypdfium2 / PDFium | PDF 재판독용 렌더링 | Apache 2.0 / BSD | |
| NumPy, Pillow | 이미지 처리 | BSD / HPND | |
| 나눔바른고딕 | 기본 글꼴 | SIL OFL 1.1 | 프로그램 동봉·결과물 사용 가능. 글꼴 파일 단독 판매 금지 |
| 맑은 고딕(Malgun Gothic) Bold | 김영주스포츠 상품택 템플릿 글꼴 | Microsoft(Windows 구성요소) | **프로그램에 동봉하지 않는다.** Windows에 기본 설치된 글꼴(C:\Windows\Fonts\malgunbd.ttf)을 찾아 윤곽선으로 변환해 쓴다. 없으면 대체하지 않고 출력 차단 |
| Ghostscript | EPS 읽기·EPS 재판독 | **AGPL v3** | **프로그램에 동봉하지 않는다.** 사용자가 별도 설치하면 자동으로 찾아 쓴다. 없으면 EPS 관련 검사는 '미검증' |

EAN-13 생성, SVG·EPS 출력은 자체 구현이라 추가 라이선스가 없다.
