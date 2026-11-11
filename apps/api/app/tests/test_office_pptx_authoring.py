"""Keep the observed PPT geometry failure out of the authoring instructions."""

from app.infrastructure.office_dsh_executor import authoring_prompt
from app.tests.test_office_skill_runtime import request


def test_pptx_uses_official_runtime_and_one_length_conversion_without_losing_sources():
    invocation = request(kind="source_report").invocation.model_copy(
        update={"output_format": "pptx"}
    )
    prompt = authoring_prompt(invocation, materialized=True)
    assert "immediately call load_workspace_dependencies" in prompt
    assert "Do not call glob/read tools for task chunks" in prompt
    assert "Load and parse ALL task JSON parts" in prompt
    assert "preserve every requested source and original line" in prompt
    assert "never wrap a Length/EMU in Inches again" in prompt
    assert "Pt only for fonts/paragraph spacing" in prompt
    assert "left + width <= slide_width" in prompt
    assert "paginate rather than clipping or dropping text" in prompt
    assert "fact blocks copy one entire source line verbatim" in prompt
    assert "Copy IDs, text_sha256 and locator programmatically" in prompt
    assert "actual slide count equals the requested count" in prompt
    assert "Put document_heading in the first content slide" in prompt
    assert "not to every line in every source" in prompt


def test_pptx_layout_instruction_does_not_change_other_office_formats():
    for output_format in ("docx", "xlsx"):
        invocation = request(kind="source_report").invocation.model_copy(
            update={"output_format": output_format}
        )
        assert "plain floating-point inches" not in authoring_prompt(invocation, materialized=True)
