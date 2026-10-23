"""On-demand deterministic derivatives of an already verified, owned artifact."""

from hashlib import sha256

from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.skill_runtime.managed import ManagedSkillError
from app.infrastructure.storage.office_artifacts import inspect_office_bytes


async def derive_office_artifact(bridge, actor, run_id, session_id, artifact_id, output):
    metadata, data = bridge.runs.download(actor, run_id, session_id, artifact_id)
    kind = metadata.filename.rsplit(".", 1)[-1]
    source_text = inspect_office_bytes(data, kind)
    if sha256(source_text.encode()).hexdigest() != metadata.verified_content_hash:
        raise ManagedSkillError("skill_verified_artifact_changed", status_code=409)
    cancellation = ExecutionCancellation()
    operations = bridge.operations
    if getattr(bridge, "agent_runtime", None) is not None:
        run = bridge.catalog.owned_run(actor, run_id, session_id=session_id)
        version, _ = bridge.catalog.store.get_version(run.skill_pin.skill_id, run.skill_pin.revision)
        operations = bridge.agent_runtime.operations(version)
    if output == "pdf":
        result = await operations.convert(data, kind, cancellation=cancellation)
        if len(result.files) != 1 or result.files[0].media_type != "application/pdf":
            raise ManagedSkillError("skill_conversion_unverifiable", status_code=409)
        import fitz
        with fitz.open(stream=result.files[0].data, filetype="pdf") as document:
            text = "\n".join(page.get_text() for page in document)
            if "".join(text.split()) != "".join(source_text.split()):
                raise ManagedSkillError("skill_conversion_content_changed", status_code=409)
    elif output == "png":
        result = await operations.render_images(data, kind, cancellation=cancellation)
        if not result.files or result.files[0].media_type != "image/png":
            raise ManagedSkillError("skill_preview_unverifiable", status_code=409)
        import io
        from PIL import Image
        with Image.open(io.BytesIO(result.files[0].data)) as image:
            if image.format != "PNG" or image.width * image.height > 24_000_000:
                raise ManagedSkillError("skill_preview_unverifiable", status_code=409)
            image.verify()
    else:
        raise ManagedSkillError("skill_artifact_format_unsupported")
    if result.source_sha256 != metadata.sha256:
        raise ManagedSkillError("skill_conversion_source_changed", status_code=409)
    # Recheck grants and exact source bytes after the native operation completes.
    current, current_data = bridge.runs.download(actor, run_id, session_id, artifact_id)
    if current != metadata or current_data != data:
        raise ManagedSkillError("skill_verified_artifact_changed", status_code=409)
    return result.files[0]
