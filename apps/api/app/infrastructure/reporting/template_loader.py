"""Load only server-owned report templates from packaged resources."""

from __future__ import annotations

import base64
from importlib.resources import files

from jinja2 import DictLoader, Environment, StrictUndefined

_TEMPLATE_RESOURCES = {
    "sales_analysis_v1": "sales_analysis_v1",
    "logistics_operations_v1": "sales_analysis_v1",
}
_ALLOWED_TEMPLATES = frozenset(_TEMPLATE_RESOURCES)
_ALLOWED_TEXT_FILES = {"report.html.j2", "report.css", "report_print.css"}
_ALLOWED_BINARY_FILES = {"dhe-brand-seal-transparent.png": "image/png"}


class ReportTemplateResourceError(LookupError):
    pass


class ReportTemplateLoader:
    def read_text(self, template_id: str, filename: str) -> str:
        if template_id not in _ALLOWED_TEMPLATES or filename not in _ALLOWED_TEXT_FILES:
            raise ReportTemplateResourceError("report template resource is not registered")
        resource = self._resource(template_id, filename)
        if not resource.is_file():
            raise ReportTemplateResourceError(f"missing packaged report template: {filename}")
        return resource.read_text(encoding="utf-8")

    def read_data_uri(self, template_id: str, filename: str) -> str:
        """Return one allowlisted packaged image as an offline-safe data URI."""

        mime_type = _ALLOWED_BINARY_FILES.get(filename)
        if template_id not in _ALLOWED_TEMPLATES or mime_type is None:
            raise ReportTemplateResourceError("report template resource is not registered")
        resource = self._resource(template_id, filename)
        if not resource.is_file():
            raise ReportTemplateResourceError(f"missing packaged report template: {filename}")
        encoded = base64.b64encode(resource.read_bytes()).decode("ascii")
        return f"data:{mime_type};base64,{encoded}"

    def template_exists(self, template_id: str, filename: str) -> bool:
        try:
            self.read_text(template_id, filename)
        except ReportTemplateResourceError:
            return False
        return True

    def environment(self, template_id: str) -> Environment:
        resources = {
            filename: self.read_text(template_id, filename) for filename in _ALLOWED_TEXT_FILES
        }
        return Environment(
            loader=DictLoader(resources),
            autoescape=True,
            undefined=StrictUndefined,
            enable_async=False,
            auto_reload=False,
        )

    @staticmethod
    def _resource(template_id: str, filename: str):
        return (
            files("app.infrastructure.reporting")
            .joinpath("templates")
            .joinpath(_TEMPLATE_RESOURCES[template_id])
            .joinpath(filename)
        )
