"""Policy refusal must survive provider retry and fallback boundaries."""


class EgressPolicyDenied(PermissionError):
    def __init__(self, code: str = "network_context_required") -> None:
        self.code = code
        super().__init__(code)
