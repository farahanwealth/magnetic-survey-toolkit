"""Operation registry, typed parameters and the provenance-recording runner.

Every processing method the user can run is registered here as an
:class:`OperationSpec`. A spec declares:

* its **input slots** (e.g. ``survey`` + optional ``base`` dataset),
* its **typed parameters** (:class:`Param`: type, default, bounds, unit, help),
* a **version** (bumped when results would change for the same parameters),
* a **description** stating principle, assumptions and limitations,
* **references** (keys into ``docs/references.md``).

The GUI builds parameter forms from these specs; recipes (replayable pipelines)
store operation name + version + parameters; :func:`run_operation` validates
parameters, runs the function, collects warnings and attaches a
:class:`~magsurvey.core.dataset.Provenance` record to every output.

The decorated functions receive their input datasets and validated parameters as
keyword arguments plus a ``ctx`` (:class:`OpContext`) used to report warnings and
progress, and to obtain the provenance to attach to outputs.
"""

from __future__ import annotations

import math
import time
import warnings as _warnings
from dataclasses import dataclass, field, replace
from typing import Any, Callable

import pandas as pd

from magsurvey._version import __version__
from magsurvey.core.dataset import (
    Dataset,
    GridDataset,
    Provenance,
    SurveyDataset,
    VolumeDataset,
    jsonable,
    new_id,
    utc_now_iso,
)
from magsurvey.core.errors import Cancelled, ParameterError, PreconditionError, ScientificWarning

PARAM_KINDS = ("float", "int", "bool", "str", "choice", "column", "floats", "text")


@dataclass(frozen=True)
class Param:
    """A typed, documented operation parameter."""

    name: str
    kind: str
    default: Any = None
    label: str = ""
    unit: str = ""
    help: str = ""
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[Any, ...] = ()
    #: If True, ``None`` is an acceptable value (meaning "not set / automatic").
    allow_none: bool = False
    #: Show only in an "advanced" section of user interfaces.
    advanced: bool = False

    def __post_init__(self) -> None:
        if self.kind not in PARAM_KINDS:
            raise ValueError(f"Unknown parameter kind {self.kind!r}")
        if self.kind == "choice" and not self.choices:
            raise ValueError(f"Choice parameter {self.name!r} needs choices")

    @property
    def display_label(self) -> str:
        lab = self.label or self.name.replace("_", " ").capitalize()
        return f"{lab} [{self.unit}]" if self.unit else lab

    def validate(self, value: Any) -> Any:
        """Coerce ``value`` to the declared type and check bounds/choices."""
        if value is None:
            if self.allow_none:
                return None
            raise ParameterError(f"Parameter '{self.name}' is required")
        k = self.kind
        try:
            if k == "float":
                value = float(value)
                if math.isnan(value):
                    raise ParameterError(f"Parameter '{self.name}' must not be NaN")
            elif k == "int":
                if isinstance(value, float) and not value.is_integer():
                    raise ParameterError(f"Parameter '{self.name}' must be an integer")
                value = int(value)
            elif k == "bool":
                if isinstance(value, str):
                    if value.strip().lower() in ("true", "1", "yes", "y"):
                        value = True
                    elif value.strip().lower() in ("false", "0", "no", "n"):
                        value = False
                    else:
                        raise ParameterError(f"Parameter '{self.name}' must be true/false")
                value = bool(value)
            elif k in ("str", "column", "text"):
                value = str(value)
            elif k == "choice":
                if value not in self.choices:
                    raise ParameterError(
                        f"Parameter '{self.name}' must be one of {list(self.choices)}, got {value!r}"
                    )
            elif k == "floats":
                if isinstance(value, str):
                    value = [float(v) for v in value.replace(";", ",").split(",") if v.strip()]
                else:
                    value = [float(v) for v in value]
        except (TypeError, ValueError) as exc:
            raise ParameterError(f"Parameter '{self.name}': cannot interpret {value!r} as {k}") from exc
        if k in ("float", "int"):
            if self.minimum is not None and value < self.minimum:
                raise ParameterError(f"Parameter '{self.name}' = {value} is below the minimum {self.minimum}")
            if self.maximum is not None and value > self.maximum:
                raise ParameterError(f"Parameter '{self.name}' = {value} is above the maximum {self.maximum}")
        return value


@dataclass(frozen=True)
class InputSlot:
    """A named dataset input of an operation."""

    name: str
    kind: str  # "survey", "grid", "volume", or "any" (a survey or a grid)
    label: str = ""
    optional: bool = False

    def accepts(self, ds: Dataset) -> bool:
        kind = getattr(ds, "kind", None)
        return kind in ("survey", "grid") if self.kind == "any" else kind == self.kind


@dataclass
class OperationOutput:
    """What an operation function returns."""

    datasets: list[Dataset] = field(default_factory=list)
    #: Diagnostics (JSON-serialisable): statistics, fitted parameters, gains...
    report: dict[str, Any] = field(default_factory=dict)
    #: Auxiliary tables (e.g. crossover table) that are not datasets.
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)


class OpContext:
    """Passed to operation functions: provenance, warnings and progress."""

    def __init__(
        self,
        spec: "OperationSpec",
        params: dict[str, Any],
        parents: tuple[str, ...],
        progress: Callable[[float, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
        base_dir: str | None = None,
    ) -> None:
        self.spec = spec
        self.params = params
        self.parents = parents
        self.base_dir = base_dir
        self.step_id = new_id()
        self.timestamp_utc = utc_now_iso()
        self.warnings: list[str] = []
        self._progress = progress
        self._cancel = cancel

    @property
    def provenance(self) -> Provenance:
        """Provenance to attach to outputs (warnings are finalised by the runner)."""
        return Provenance(
            operation=self.spec.name,
            parameters=jsonable(self.params),
            parents=self.parents,
            operation_version=self.spec.version,
            timestamp_utc=self.timestamp_utc,
            software_version=__version__,
            warnings=tuple(self.warnings),
            step_id=self.step_id,
        )

    def resolve_path(self, path: str) -> str:
        """Resolve a (possibly project-relative) file path against ``base_dir``."""
        import os

        if self.base_dir and not os.path.isabs(path):
            return os.path.join(self.base_dir, path)
        return path

    def warn(self, message: str) -> None:
        """Record a scientific warning for the user (shown in GUI, stored in history)."""
        if message not in self.warnings:
            self.warnings.append(message)

    def progress(self, fraction: float, message: str = "") -> None:
        """Report progress; also the point at which a stopped operation ends."""
        if self.cancelled():
            raise Cancelled
        if self._progress is not None:
            self._progress(max(0.0, min(1.0, float(fraction))), message)

    def cancelled(self) -> bool:
        return bool(self._cancel and self._cancel())


@dataclass(frozen=True)
class OperationSpec:
    name: str
    title: str
    category: str
    func: Callable[..., OperationOutput]
    inputs: tuple[InputSlot, ...] = ()
    params: tuple[Param, ...] = ()
    version: str = "1"
    description: str = ""
    references: tuple[str, ...] = ()

    def param(self, name: str) -> Param:
        for p in self.params:
            if p.name == name:
                return p
        raise KeyError(name)

    def validate_params(self, params: dict[str, Any] | None) -> dict[str, Any]:
        params = dict(params or {})
        known = {p.name for p in self.params}
        unknown = set(params) - known
        if unknown:
            raise ParameterError(f"Operation '{self.name}' has no parameter(s) {sorted(unknown)}")
        out = {}
        for p in self.params:
            out[p.name] = p.validate(params.get(p.name, p.default))
        return out

    def defaults(self) -> dict[str, Any]:
        return {p.name: p.default for p in self.params}


@dataclass
class ProcessingStep:
    """One entry of the processing history."""

    step_id: str
    operation: str
    operation_version: str
    parameters: dict[str, Any]
    inputs: dict[str, str]
    outputs: list[str]
    timestamp_utc: str
    duration_s: float
    software_version: str
    warnings: list[str] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "operation": self.operation,
            "operation_version": self.operation_version,
            "parameters": jsonable(self.parameters),
            "inputs": dict(self.inputs),
            "outputs": list(self.outputs),
            "timestamp_utc": self.timestamp_utc,
            "duration_s": self.duration_s,
            "software_version": self.software_version,
            "warnings": list(self.warnings),
            "report": jsonable(self.report),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ProcessingStep":
        return cls(
            step_id=d["step_id"],
            operation=d["operation"],
            operation_version=str(d.get("operation_version", "1")),
            parameters=dict(d.get("parameters", {})),
            inputs=dict(d.get("inputs", {})),
            outputs=list(d.get("outputs", [])),
            timestamp_utc=d.get("timestamp_utc", ""),
            duration_s=float(d.get("duration_s", 0.0)),
            software_version=d.get("software_version", ""),
            warnings=list(d.get("warnings", [])),
            report=dict(d.get("report", {})),
        )


@dataclass
class OperationResult:
    step: ProcessingStep
    outputs: list[Dataset]
    report: dict[str, Any]
    tables: dict[str, pd.DataFrame]

    @property
    def warnings(self) -> list[str]:
        return self.step.warnings

    @property
    def output(self) -> Dataset:
        """The first (primary) output dataset."""
        if not self.outputs:
            raise PreconditionError(f"Operation '{self.step.operation}' produced no dataset")
        return self.outputs[0]


REGISTRY: dict[str, OperationSpec] = {}


def operation(
    name: str,
    *,
    title: str,
    category: str,
    inputs: tuple[InputSlot, ...] = (),
    params: tuple[Param, ...] = (),
    version: str = "1",
    description: str = "",
    references: tuple[str, ...] = (),
) -> Callable[[Callable[..., OperationOutput]], Callable[..., OperationOutput]]:
    """Decorator registering an operation function."""

    slot_names = {s.name for s in inputs}
    clash = slot_names & {p.name for p in params}
    if clash or "ctx" in slot_names:
        raise ValueError(f"Operation {name}: input/parameter name clash {clash}")

    def deco(func: Callable[..., OperationOutput]) -> Callable[..., OperationOutput]:
        if name in REGISTRY and REGISTRY[name].func is not func:
            # Re-registration (e.g. module reload) replaces the previous spec.
            pass
        REGISTRY[name] = OperationSpec(
            name=name,
            title=title,
            category=category,
            func=func,
            inputs=inputs,
            params=params,
            version=version,
            description=description.strip(),
            references=references,
        )
        return func

    return deco


def get_operation(name: str) -> OperationSpec:
    load_all_operations()
    try:
        return REGISTRY[name]
    except KeyError:
        raise ParameterError(f"Unknown operation {name!r}") from None


def list_operations(category: str | None = None) -> list[OperationSpec]:
    load_all_operations()
    specs = sorted(REGISTRY.values(), key=lambda s: (s.category, s.title))
    return [s for s in specs if category is None or s.category == category]


_LOADED = False


def load_all_operations() -> None:
    """Import every module that registers operations (idempotent)."""
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    # Imported for their registration side effects.
    from magsurvey import ops  # noqa: F401


def run_operation(
    name: str,
    inputs: dict[str, Dataset] | None = None,
    params: dict[str, Any] | None = None,
    *,
    progress: Callable[[float, str], None] | None = None,
    cancel: Callable[[], bool] | None = None,
    base_dir: str | None = None,
) -> OperationResult:
    """Validate, execute and record an operation.

    Returns an :class:`OperationResult` whose outputs carry a complete
    :class:`Provenance`. Python warnings of category :class:`ScientificWarning`
    raised inside the operation are captured into the step's warning list.
    """
    spec = get_operation(name)
    inputs = dict(inputs or {})
    p = spec.validate_params(params)

    slot_names = {s.name for s in spec.inputs}
    extra = set(inputs) - slot_names
    if extra:
        raise ParameterError(f"Operation '{name}' has no input slot(s) {sorted(extra)}")
    for slot in spec.inputs:
        ds = inputs.get(slot.name)
        if ds is None:
            if not slot.optional:
                raise ParameterError(f"Operation '{name}' requires input '{slot.name}' ({slot.kind})")
            inputs[slot.name] = None  # type: ignore[assignment]
            continue
        if not slot.accepts(ds):
            raise PreconditionError(
                f"Input '{slot.name}' of '{spec.title}' must be a {slot.kind} dataset; "
                f"got {getattr(ds, 'name', type(ds).__name__)!r} ({getattr(ds, 'kind', type(ds).__name__)})."
            )

    parents = tuple(ds.id for ds in inputs.values() if ds is not None)
    ctx = OpContext(spec, p, parents, progress=progress, cancel=cancel, base_dir=base_dir)
    t0 = time.perf_counter()
    with _warnings.catch_warnings(record=True) as caught:
        _warnings.simplefilter("always", ScientificWarning)
        out = spec.func(ctx=ctx, **inputs, **p)
    if ctx.cancelled():
        raise Cancelled
    for w in caught:
        if issubclass(w.category, ScientificWarning):
            ctx.warn(str(w.message))
        else:  # re-emit unrelated warnings
            _warnings.warn_explicit(w.message, w.category, w.filename, w.lineno)
    duration = time.perf_counter() - t0
    if not isinstance(out, OperationOutput):
        raise TypeError(f"Operation {name} must return OperationOutput, got {type(out)}")

    final_prov = ctx.provenance
    finalised: list[Dataset] = []
    for ds in out.datasets:
        meta = replace(ds.meta, provenance=final_prov)
        if isinstance(ds, GridDataset):
            # Avoid re-validating/copying: construct directly with new metadata.
            g = object.__new__(GridDataset)
            for attr in ("values", "x0", "y0", "dx", "dy"):
                object.__setattr__(g, attr, getattr(ds, attr))
            object.__setattr__(g, "meta", meta)
            finalised.append(g)
        elif isinstance(ds, SurveyDataset):
            finalised.append(SurveyDataset(data=ds.data, roles=ds.roles, meta=meta))
        elif isinstance(ds, VolumeDataset):
            finalised.append(replace(ds, meta=meta))
        else:  # pragma: no cover - defensive
            raise TypeError(type(ds))

    step = ProcessingStep(
        step_id=ctx.step_id,
        operation=name,
        operation_version=spec.version,
        parameters=jsonable(p),
        inputs={k: v.id for k, v in inputs.items() if v is not None},
        outputs=[d.id for d in finalised],
        timestamp_utc=ctx.timestamp_utc,
        duration_s=round(duration, 4),
        software_version=__version__,
        warnings=list(ctx.warnings),
        report=jsonable(out.report),
    )
    return OperationResult(step=step, outputs=finalised, report=out.report, tables=out.tables)
