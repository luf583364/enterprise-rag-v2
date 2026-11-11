"""User task identity excludes history projections and transport negotiation."""

TRANSPORT_FIELDS = frozenset(
    {
        "history",
        "stream",
        "expected_session_revision",
        "client_correlation_id",
        "routing_trace_id",
        "execution_progress_version",
        "report_delivery_progress_version",
        "delivery_stream_version",
        "verified_section_stream_version",
    }
)


def chat_request_binding(request):
    return request.model_dump(mode="json", exclude=TRANSPORT_FIELDS)
