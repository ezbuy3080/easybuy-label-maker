"""화면 전체가 공유하는 작업 상태."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, Signal

from ..data.excel_io import Workbook
from ..data.mapping import Mapping
from ..data.products import Product, summary, validate_products
from ..layout.template import Template, TemplateStore

DEFAULT_TEMPLATES = {"sticker": "기본_가로형_바코드스티커_80x40", "tag": "기본_세로형_상품택"}
KIND_LABEL = {"sticker": "바코드스티커", "tag": "상품택"}


def data_dir() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation) or str(Path.home() / ".easybuy_label_maker")
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


class AppState(QObject):
    products_changed = Signal()  # 목록·값·검증 결과가 바뀜
    current_product_changed = Signal(int)
    templates_changed = Signal()  # 보관함 목록 변경

    def __init__(self, template_dir: Path | None = None):
        super().__init__()
        self.workbook: Workbook | None = None
        self.sheet_name: str | None = None
        self.mapping: Mapping | None = None
        self.products: list[Product] = []
        self.current_index: int = -1
        self.store = TemplateStore(template_dir or (data_dir() / "templates"))
        self.active_templates: dict[str, str] = dict(DEFAULT_TEMPLATES)
        self.job_path: Path | None = None
        self.history: list[dict] = []
        self.eps_scans: list = []

    # 상품 --------------------------------------------------------------
    def set_products(self, products: list[Product]) -> None:
        self.products = products
        validate_products(self.products)
        self.current_index = 0 if products else -1
        self.products_changed.emit()
        self.current_product_changed.emit(self.current_index)

    def revalidate(self) -> None:
        validate_products(self.products)
        self.products_changed.emit()

    def set_current(self, i: int) -> None:
        if 0 <= i < len(self.products) and i != self.current_index:
            self.current_index = i
            self.current_product_changed.emit(i)

    @property
    def current(self) -> Product | None:
        if 0 <= self.current_index < len(self.products):
            return self.products[self.current_index]
        return None

    def summary(self) -> dict[str, int]:
        return summary(self.products)

    # 작업 ---------------------------------------------------------------
    def to_job(self):
        from ..data.job import Job
        return Job(name=self.job_path.stem if self.job_path else "", sheet=self.sheet_name,
                   excel_path=str(self.workbook.path) if self.workbook else "", mapping=self.mapping,
                   products=self.products, active_templates=dict(self.active_templates), history=list(self.history))

    def apply_job(self, job) -> None:
        self.mapping = job.mapping
        self.sheet_name = job.sheet
        self.history = list(job.history)
        for k, v in job.active_templates.items():
            if v in self.store.names():
                self.active_templates[k] = v
        self.set_products(job.products)
        self.templates_changed.emit()

    # 템플릿 ------------------------------------------------------------
    def template(self, kind: str) -> Template:
        return self.store.load(self.active_templates[kind])
