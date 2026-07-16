"""Load only server-owned report templates from packaged resources."""

from __future__ import annotations

from importlib.resources import files

from jinja2 import DictLoader, Environment, StrictUndefined

_ALLOWED_TEMPLATES = {"sales_analysis_v1"}
_ALLOWED_FILES = {"report.html.j2", "report.css", "report_print.css"}


class ReportTemplateResourceError(LookupError):
    pass


class ReportTemplateLoader:
    def read_text(self, template_id: str, filename: str) -> str:
        if template_id not in _ALLOWED_TEMPLATES or filename not in _ALLOWED_FILES:
            raise ReportTemplateResourceError("report template resource is not registered")
        resource = (
            files("app.infrastructure.reporting")
            .joinpath("templates")
            .joinpath(template_id)
            .joinpath(filename)
        )
        if not resource.is_file():
            raise ReportTemplateResourceError(f"missing packaged report template: {filename}")
        return resource.read_text(encoding="utf-8")

    def template_exists(self, template_id: str, filename: str) -> bool:
        try:
            self.read_text(template_id, filename)
        except ReportTemplateResourceError:
            return False
        return True

    def environment(self, template_id: str) -> Environment:
        resources = {filename: self.read_text(template_id, filename) for filename in _ALLOWED_FILES}
        return Environment(
            loader=DictLoader(resources),
            autoescape=True,
            undefined=StrictUndefined,
            enable_async=False,
            auto_reload=False,
        )
