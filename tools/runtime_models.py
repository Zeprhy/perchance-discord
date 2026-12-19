from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

RuntimeKind = Literal["native", "docker"]

RUNTIME_NATIVE: RuntimeKind = "native"
RUNTIME_DOCKER: RuntimeKind = "docker"

STATE_STOPPED = "stopped"
STATE_STARTING = "starting"
STATE_HEALTHY = "healthy"
STATE_DEGRADED = "degraded"
STATE_ERROR = "error"
STATE_UNKNOWN = "unknown"
STATE_CRASHED = "crashed"
STATE_RECOVERY = "recovery"
STATE_BRIDGE_UNAVAILABLE = "bridge_unavailable"


@dataclass
class PreflightCheck:
    name: str
    ok: bool
    detail: str = ""
    fix_hint: str = ""
    severity: str = "error"  # "error" | "warning"

    def as_text(self) -> str:
        mark = "OK" if self.ok else ("WARN" if self.severity == "warning" else "GAGAL")
        text = f"[{mark}] {self.name}: {self.detail}" if self.detail else f"[{mark}] {self.name}"
        if not self.ok and self.fix_hint:
            text += f" ({self.fix_hint})"
        return text


@dataclass
class PreflightResult:
    checks: list[PreflightCheck] = field(default_factory=list)

    def add(
        self,
        name: str,
        ok: bool,
        detail: str = "",
        *,
        fix_hint: str = "",
        severity: str = "error",
    ) -> None:
        self.checks.append(
            PreflightCheck(
                name=name,
                ok=bool(ok),
                detail=detail,
                fix_hint=fix_hint,
                severity=severity,
            )
        )

    @property
    def errors(self) -> list[PreflightCheck]:
        return [c for c in self.checks if not c.ok and c.severity == "error"]

    @property
    def warnings(self) -> list[PreflightCheck]:
        return [c for c in self.checks if not c.ok and c.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        lines = [c.as_text() for c in self.checks]
        return "\n".join(lines) if lines else "(tidak ada pemeriksaan)"


@dataclass
class ComponentStatus:
    name: str
    label: str
    state: str = STATE_UNKNOWN
    detail: str = ""
    pid: int | None = None
    container_id: str | None = None
    source: str = ""


@dataclass
class RuntimeStatus:
    kind: str
    overall: str = STATE_UNKNOWN
    components: list[ComponentStatus] = field(default_factory=list)
    health_ok: bool = False
    health_detail: str = ""
    conflicts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def component(self, name: str) -> ComponentStatus | None:
        for comp in self.components:
            if comp.name == name:
                return comp
        return None


@dataclass
class DetectionReport:
    native_running: bool = False
    native_components: list[ComponentStatus] = field(default_factory=list)
    docker_available: bool | None = None
    docker_running: bool = False
    docker_components: list[ComponentStatus] = field(default_factory=list)
    active_kind: str | None = None
    port_8000_owner: str = ""
    conflicts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    docker_detail: str = ""


@dataclass
class CommandResult:
    ok: bool
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def success(cls, message: str = "", **data: Any) -> "CommandResult":
        return cls(ok=True, message=message, data=dict(data))

    @classmethod
    def failure(cls, message: str, **data: Any) -> "CommandResult":
        return cls(ok=False, message=message, data=dict(data))


def display_path(path: Path) -> str:
    try:
        return str(path)
    except Exception:
        return repr(path)
