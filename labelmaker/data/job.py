"""작업 저장·열기·자동 저장.

작업 파일(.lmjob, JSON)에 엑셀에서 읽은 원본 값과 사용자 수정값을 함께 저장하므로
엑셀 파일이 옮겨지거나 바뀌어도 작업을 그대로 다시 열 수 있다. 외부로 전송하지 않는다.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .mapping import Mapping
from .products import Product

JOB_VERSION = 1


@dataclass
class Job:
    name: str = ""
    excel_path: str = ""
    sheet: str | None = None
    mapping: Mapping | None = None
    products: list[Product] = field(default_factory=list)
    active_templates: dict[str, str] = field(default_factory=dict)
    output_dir: str = ""
    saved_at: str = ""
    history: list[dict] = field(default_factory=list)  # 출력 기록 {at, out_dir, ok, blocked, failed}

    def to_json(self) -> str:
        d = {
            "version": JOB_VERSION, "name": self.name, "excel_path": self.excel_path, "sheet": self.sheet,
            "mapping": json.loads(self.mapping.to_json()) if self.mapping else None,
            "products": [{"row": p.row_number, "original": p.original, "overrides": p.overrides,
                          "selected": p.selected, "eps_file": p.eps_file} for p in self.products],
            "active_templates": self.active_templates, "output_dir": self.output_dir,
            "saved_at": _dt.datetime.now().isoformat(timespec="seconds"), "history": self.history,
        }
        return json.dumps(d, ensure_ascii=False, indent=1)

    @classmethod
    def from_json(cls, text: str) -> "Job":
        d = json.loads(text)
        j = cls(name=d.get("name", ""), excel_path=d.get("excel_path", ""), sheet=d.get("sheet"),
                active_templates=d.get("active_templates", {}), output_dir=d.get("output_dir", ""),
                saved_at=d.get("saved_at", ""), history=d.get("history", []))
        if d.get("mapping"):
            j.mapping = Mapping.from_json(json.dumps(d["mapping"]))
        for pd in d.get("products", []):
            p = Product(pd["row"], dict(pd["original"]), dict(pd.get("overrides", {})))
            p.selected = pd.get("selected", True)
            p.eps_file = pd.get("eps_file", "")
            j.products.append(p)
        return j

    def save(self, path: str | Path) -> Path:
        """임시 파일에 쓴 뒤 바꿔치기(저장 중 꺼져도 기존 파일 보존)."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(self.to_json(), encoding="utf-8")
        os.replace(tmp, p)
        return p

    @classmethod
    def load(cls, path: str | Path) -> "Job":
        return cls.from_json(Path(path).read_text(encoding="utf-8"))
