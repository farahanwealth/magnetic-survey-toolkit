"""Projects: a folder holding raw files, immutable datasets and the processing history.

Layout::

    <project>/
      project.json           metadata, dataset registry, processing history (JSON, human-readable)
      raw/                   byte-identical copies of imported files (SHA-256 recorded)
      datasets/<id>.parquet  survey datasets  (+ <id>.json metadata)
      grids/<id>.npz         grids            (+ <id>.json metadata)
      tables/                auxiliary tables (e.g. crossover tables) per processing step
      exports/  reports/

Reproducibility
---------------
Every dataset (except raw imports) is produced by a recorded
:class:`~magsurvey.core.operations.ProcessingStep`. :meth:`Project.export_recipe`
writes the chain of steps that produced chosen datasets — operation names,
versions, parameters and input references — and :meth:`Project.replay` re-runs
such a recipe (optionally on different raw files) and reports whether outputs are
bit-identical to the originals.
"""

from __future__ import annotations

import json
import shutil
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from magsurvey._version import __version__
from magsurvey.core.dataset import (
    Dataset, DatasetMeta, GridDataset, SurveyDataset, VolumeDataset, jsonable, utc_now_iso,
)
from magsurvey.core.errors import MagSurveyError
from magsurvey.core.operations import OperationResult, ProcessingStep, get_operation, run_operation
from magsurvey.io.grids import load_grid_npz, save_grid_npz
from magsurvey.io.tabular import ImportSpec, sha256_file
from magsurvey.io.volumes import load_volume_npz, save_volume_npz

PROJECT_FILE = "project.json"
FORMAT = "magsurvey-project"
FORMAT_VERSION = 1
RECIPE_FORMAT = "magsurvey-recipe"
SUBDIRS = ("raw", "datasets", "grids", "tables", "exports", "reports")


class ProjectError(MagSurveyError):
    pass


def _save_survey(ds: SurveyDataset, root: Path) -> str:
    rel = f"datasets/{ds.id}.parquet"
    ds.data.to_parquet(root / rel, index=False)
    meta = ds.meta.to_dict()
    meta["column_roles"] = ds.roles.mapped()
    (root / f"datasets/{ds.id}.json").write_text(json.dumps(meta, indent=2, default=str))
    return rel


def _load_survey(root: Path, rel: str) -> SurveyDataset:
    from magsurvey.core.dataset import ColumnRoles

    p = root / rel
    md = json.loads(p.with_suffix(".json").read_text())
    roles = ColumnRoles.from_dict(md.pop("column_roles", {}))
    return SurveyDataset(data=_read_parquet(p), roles=roles, meta=DatasetMeta.from_dict(md))


def _read_parquet(p: Path) -> pd.DataFrame:
    """Read a dataset table. Arrow's buffers are released column by column as they
    are converted (pandas >= 3), so loading needs about the table's size, not twice it."""
    try:
        return pd.read_parquet(p, to_pandas_kwargs={"self_destruct": True, "split_blocks": True})
    except TypeError:  # pandas < 3 has no to_pandas_kwargs
        return pd.read_parquet(p)


#: Datasets loaded from disk are kept in memory up to about this many bytes; the
#: least recently used are then dropped (and read again from disk when needed).
#: A survey of 24 million records with a dozen columns is about 2.5 GB.
CACHE_BYTES = 2_000_000_000


def _nbytes(ds: Dataset) -> int:
    try:
        if isinstance(ds, (GridDataset, VolumeDataset)):
            return int(ds.values.nbytes)
        return int(ds.data.memory_usage(index=False, deep=False).sum())
    except Exception:  # noqa: BLE001 - only used to bound the cache
        return 0


class Project:
    """A processing project on disk."""

    def __init__(self, root: Path, data: dict[str, Any]):
        self.root = Path(root)
        self._data = data
        self._cache: OrderedDict[str, Dataset] = OrderedDict()
        self.cache_bytes = CACHE_BYTES

    def _remember(self, ds: Dataset) -> None:
        """Keep ``ds`` in the cache, dropping the least recently used beyond ``cache_bytes``
        (the dataset just added always stays)."""
        self._cache[ds.id] = ds
        self._cache.move_to_end(ds.id)
        self._shrink()

    def _shrink(self) -> None:
        total = sum(_nbytes(d) for d in self._cache.values())
        while total > self.cache_bytes and len(self._cache) > 1:
            _, old = self._cache.popitem(last=False)
            total -= _nbytes(old)

    # ------------------------------------------------------------------ creation
    @classmethod
    def create(cls, root: str | Path, name: str, *, description: str = "", survey: dict | None = None,
               overwrite: bool = False) -> "Project":
        root = Path(root)
        if (root / PROJECT_FILE).exists() and not overwrite:
            raise ProjectError(f"A project already exists at {root}")
        if root.exists() and any(root.iterdir()) and not (root / PROJECT_FILE).exists():
            raise ProjectError(f"Folder {root} is not empty; choose an empty or new folder for the project.")
        root.mkdir(parents=True, exist_ok=True)
        for d in SUBDIRS:
            (root / d).mkdir(exist_ok=True)
        data = {
            "format": FORMAT, "format_version": FORMAT_VERSION, "name": name, "description": description,
            "created_utc": utc_now_iso(), "software_version": __version__, "survey": survey or {},
            "notes": "", "raw_files": {}, "datasets": {}, "history": [],
        }
        p = cls(root, data)
        p.save()
        return p

    @classmethod
    def open(cls, root: str | Path) -> "Project":
        root = Path(root)
        f = root / PROJECT_FILE
        if not f.is_file():
            raise ProjectError(f"No {PROJECT_FILE} in {root}")
        data = json.loads(f.read_text())
        if data.get("format") != FORMAT:
            raise ProjectError(f"{f} is not a magsurvey project file")
        if int(data.get("format_version", 0)) > FORMAT_VERSION:
            raise ProjectError("This project was written by a newer version of the software.")
        for d in SUBDIRS:
            (root / d).mkdir(exist_ok=True)
        return cls(root, data)

    def save(self) -> None:
        tmp = self.root / (PROJECT_FILE + ".tmp")
        tmp.write_text(json.dumps(jsonable(self._data), indent=2, default=str))
        tmp.replace(self.root / PROJECT_FILE)

    # ------------------------------------------------------------------ properties
    @property
    def name(self) -> str:
        return self._data["name"]

    @property
    def description(self) -> str:
        return self._data.get("description", "")

    @property
    def survey(self) -> dict:
        return self._data.setdefault("survey", {})

    @property
    def notes(self) -> str:
        return self._data.get("notes", "")

    @notes.setter
    def notes(self, text: str) -> None:
        self._data["notes"] = text
        self.save()

    def update_metadata(self, **changes: Any) -> None:
        for k in ("name", "description", "survey"):
            if k in changes:
                self._data[k] = changes[k]
        self.save()

    @property
    def history(self) -> list[ProcessingStep]:
        return [ProcessingStep.from_dict(s) for s in self._data["history"]]

    def dataset_entries(self) -> dict[str, dict[str, Any]]:
        return dict(self._data["datasets"])

    # ------------------------------------------------------------------ datasets
    def get(self, dataset_id: str) -> Dataset:
        if dataset_id in self._cache:
            self._cache.move_to_end(dataset_id)
            self._shrink()
            return self._cache[dataset_id]
        e = self._data["datasets"].get(dataset_id)
        if e is None:
            raise ProjectError(f"Unknown dataset id {dataset_id}")
        ds: Dataset
        if e["kind"] == "grid":
            ds = load_grid_npz(self.root / e["path"])
        elif e["kind"] == "volume":
            ds = load_volume_npz(self.root / e["path"])
        else:
            ds = _load_survey(self.root, e["path"])
        self._remember(ds)
        return ds

    def find(self, name: str) -> Dataset:
        """Dataset by (unique) name."""
        hits = [i for i, e in self._data["datasets"].items() if e["name"] == name]
        if len(hits) != 1:
            raise ProjectError(f"{len(hits)} datasets named {name!r}")
        return self.get(hits[0])

    def add_dataset(self, ds: Dataset, *, role: str = "derived") -> str:
        if ds.id in self._data["datasets"]:
            raise ProjectError(f"Dataset {ds.id} already registered")
        if isinstance(ds, GridDataset):
            rel = f"grids/{ds.id}.npz"
            save_grid_npz(ds, self.root / rel)
        elif isinstance(ds, VolumeDataset):
            rel = f"grids/{ds.id}.npz"
            save_volume_npz(ds, self.root / rel)
        else:
            rel = _save_survey(ds, self.root)
        prov = ds.meta.provenance
        self._data["datasets"][ds.id] = {
            "name": ds.name, "kind": ds.kind, "path": rel, "role": role,
            "field_kind": ds.meta.field_kind.value, "synthetic": ds.meta.is_synthetic,
            "parents": list(prov.parents) if prov else [], "step_id": prov.step_id if prov else None,
            "created_utc": utc_now_iso(), "content_hash": ds.content_hash(),
        }
        self._remember(ds)
        self.save()
        return ds.id

    def remove_dataset(self, dataset_id: str) -> None:
        """Remove a derived dataset (raw imports are protected). History is kept."""
        e = self._data["datasets"].get(dataset_id)
        if e is None:
            raise ProjectError("Unknown dataset")
        if e["role"] == "import":
            raise ProjectError("Imported datasets are protected; they reference the original raw files.")
        children = [i for i, d in self._data["datasets"].items() if dataset_id in d.get("parents", [])]
        if children:
            raise ProjectError(f"Dataset has {len(children)} derived dataset(s); remove those first.")
        p = self.root / e["path"]
        for f in (p, p.with_suffix(".json")):
            if f.exists():
                f.unlink()
        del self._data["datasets"][dataset_id]
        self._cache.pop(dataset_id, None)
        self.save()

    # ------------------------------------------------------------------ raw files
    def store_raw_file(self, path: str | Path, companions: list[str | Path] | tuple = ()) -> str:
        """Copy a file into raw/ (byte-identical). Returns the project-relative path.

        ``companions`` are files that must sit next to it under the same name
        stem to be read, such as the ``.dfn`` (and ``.met``/``.prj``/``.des``) of
        an ASEG-GDF2 ``.dat``. They are copied with the same stem and recorded
        with their own hashes.
        """
        src = Path(path)
        comps = [Path(c) for c in companions]
        digest = sha256_file(src)
        comp_digests = [sha256_file(c) for c in comps]
        raw = self.root / "raw"
        for rel, info in self._data["raw_files"].items():
            if info["sha256"] == digest and not info.get("companion_of"):
                stored = self.root / rel
                if all(stored.with_suffix(c.suffix).is_file()
                       and sha256_file(stored.with_suffix(c.suffix)) == d for c, d in zip(comps, comp_digests)):
                    return rel
        stem, k = src.stem, 1
        while any((raw / f"{stem}{s}").exists() for s in [src.suffix, *(c.suffix for c in comps)]):
            stem = f"{src.stem}_{k}"
            k += 1
        stored_rel = []
        for f, d in [(src, digest), *zip(comps, comp_digests)]:
            dest = raw / f"{stem}{f.suffix}"
            shutil.copy2(f, dest)
            if sha256_file(dest) != d:
                raise ProjectError(f"Copy of raw file {f.name} does not match the original hash")
            stored_rel.append((f"raw/{dest.name}", f, d, dest))
        rel = stored_rel[0][0]
        for r, f, d, dest in stored_rel:
            entry = {"sha256": d, "original_path": str(f), "imported_utc": utc_now_iso(),
                     "bytes": dest.stat().st_size}
            if r != rel:
                entry["companion_of"] = rel
            self._data["raw_files"][r] = entry
        self.save()
        return rel

    def verify_raw_files(self) -> dict[str, bool]:
        """Check that every stored raw file still matches its recorded SHA-256."""
        return {rel: (self.root / rel).is_file() and sha256_file(self.root / rel) == info["sha256"]
                for rel, info in self._data["raw_files"].items()}

    # ------------------------------------------------------------------ running
    def register_result(self, result: OperationResult, *, role: str = "derived") -> list[str]:
        """Persist the outputs and history step of an operation result."""
        ids = [self.add_dataset(ds, role=role) for ds in result.outputs]
        step = result.step.to_dict()
        if result.tables:
            step["tables"] = {}
            for name, df in result.tables.items():
                rel = f"tables/{result.step.step_id}_{name}.csv"
                df.to_csv(self.root / rel, index=False)
                step["tables"][name] = rel
        self._data["history"].append(step)
        self.save()
        return ids

    def run(self, name: str, inputs: dict[str, str | Dataset] | None = None, params: dict | None = None,
            progress: Callable[[float, str], None] | None = None) -> OperationResult:
        resolved = {k: (self.get(v) if isinstance(v, str) else v) for k, v in (inputs or {}).items()}
        result = run_operation(name, resolved, params, progress=progress, base_dir=str(self.root))
        self.register_result(result, role="import" if name.startswith("io.import") else "derived")
        return result

    def store_import_file(self, path: str | Path, fmt: str = "auto") -> str:
        """Store a survey file for import. An ASEG-GDF2 ``.dat`` is stored together with
        its ``.dfn`` (and ``.des``/``.met``/``.prj``), which it cannot be read without."""
        from magsurvey.io import aseg_gdf
        from magsurvey.io.tabular import resolve_format

        if resolve_format(fmt, path) == "aseg_gdf2":
            main = aseg_gdf.data_file(path)
            comps = [q for suffix, q in sorted(aseg_gdf.sidecars(main).items()) if suffix != ".dat"]
            return self.store_raw_file(main, comps)
        return self.store_raw_file(path)

    def import_table(self, spec: ImportSpec | dict) -> OperationResult:
        spec = ImportSpec.from_dict(spec) if isinstance(spec, dict) else spec
        rel = self.store_import_file(spec.path, spec.format)
        d = spec.to_dict()
        d["path"] = rel
        return self.run("io.import_table", params={"spec": json.dumps(d)})

    def import_iaga2002(self, paths: str | Path | list[str | Path], time_zone: str = "UTC",
                        f_source: str = "auto", name: str = "") -> OperationResult:
        """Import IAGA-2002 observatory file(s) of one station as a base-station dataset."""
        plist = [paths] if isinstance(paths, (str, Path)) else list(paths)
        rels = [self.store_raw_file(p) for p in plist]
        return self.run("io.import_iaga2002", params={"path": ";".join(rels), "time_zone": time_zone,
                                                      "f_source": f_source, "name": name})

    def import_grid(self, path: str | Path, field_kind: str = "unknown", unit: str = "nT") -> OperationResult:
        from magsurvey.io import geosoft_grd

        # a Geosoft grid's coordinate system is in a file beside it
        comps = geosoft_grd.sidecars(path) if geosoft_grd.is_geosoft_grd(path) else []
        rel = self.store_raw_file(path, comps)
        return self.run("io.import_grid", params={"path": rel, "field_kind": field_kind, "unit": unit})

    def add_external(self, ds: Dataset) -> str:
        """Register a dataset created outside an operation (e.g. in a notebook)."""
        return self.add_dataset(ds, role="external")

    # ------------------------------------------------------------------ lineage & recipes
    def _step(self, step_id: str) -> dict | None:
        for s in self._data["history"]:
            if s["step_id"] == step_id:
                return s
        return None

    def lineage(self, dataset_id: str) -> list[ProcessingStep]:
        """Steps (in history order) that produced ``dataset_id`` from raw data."""
        needed: set[str] = set()
        stack = [dataset_id]
        while stack:
            did = stack.pop()
            e = self._data["datasets"].get(did)
            if not e or not e.get("step_id"):
                continue
            if e["step_id"] in needed:
                continue
            needed.add(e["step_id"])
            st = self._step(e["step_id"])
            if st:
                stack.extend(st["inputs"].values())
        return [ProcessingStep.from_dict(s) for s in self._data["history"] if s["step_id"] in needed]

    def export_recipe(self, dataset_ids: list[str] | None = None) -> dict[str, Any]:
        """A replayable description of the processing that produced the datasets
        (default: all datasets in the project)."""
        ids = dataset_ids or list(self._data["datasets"])
        steps: dict[str, ProcessingStep] = {}
        for did in ids:
            for s in self.lineage(did):
                steps[s.step_id] = s
        order = [s["step_id"] for s in self._data["history"] if s["step_id"] in steps]
        out_hashes = {did: e["content_hash"] for did, e in self._data["datasets"].items()}
        return {
            "format": RECIPE_FORMAT, "version": 1, "software_version": __version__, "created_utc": utc_now_iso(),
            "project": self.name,
            "raw_files": {rel: {"sha256": info["sha256"]} for rel, info in self._data["raw_files"].items()},
            "steps": [{
                "step_id": steps[i].step_id, "operation": steps[i].operation,
                "operation_version": steps[i].operation_version, "parameters": steps[i].parameters,
                "inputs": steps[i].inputs, "outputs": steps[i].outputs,
                "output_hashes": [out_hashes.get(o) for o in steps[i].outputs],
            } for i in order],
        }

    def save_recipe(self, path: str | Path, dataset_ids: list[str] | None = None) -> Path:
        path = Path(path)
        path.write_text(json.dumps(jsonable(self.export_recipe(dataset_ids)), indent=2))
        return path

    def replay(self, recipe: dict[str, Any] | str | Path, *, raw_file_map: dict[str, str] | None = None,
               progress: Callable[[float, str], None] | None = None) -> dict[str, Any]:
        """Re-run a recipe in this project.

        ``raw_file_map`` maps recipe raw paths (``raw/x.csv``) to replacement files
        (e.g. a new survey with the same layout). Returns a summary with the id
        mapping, warnings and a per-output reproducibility check (identical content
        hash to the recipe's original output).
        """
        if not isinstance(recipe, dict):
            recipe = json.loads(Path(recipe).read_text())
        if recipe.get("format") != RECIPE_FORMAT:
            raise ProjectError("Not a magsurvey recipe")
        raw_file_map = raw_file_map or {}
        id_map: dict[str, str] = {}
        checks: list[dict[str, Any]] = []
        notes: list[str] = []
        steps = recipe["steps"]
        for n, st in enumerate(steps):
            spec = get_operation(st["operation"])
            if spec.version != st["operation_version"]:
                notes.append(f"{st['operation']}: recipe version {st['operation_version']} vs installed "
                             f"{spec.version}; results may differ.")
            params = dict(st["parameters"])
            if st["operation"] == "io.import_table":
                d = json.loads(params["spec"])
                src = raw_file_map.get(d["path"])
                if src:
                    d["path"] = self.store_import_file(src, d.get("format", "auto"))
                elif not (self.root / d["path"]).is_file():
                    raise ProjectError(f"Raw file {d['path']} missing; supply it via raw_file_map.")
                params["spec"] = json.dumps(d)
            elif st["operation"] == "io.import_grid":
                src = raw_file_map.get(params["path"])
                if src:
                    params["path"] = self.store_raw_file(src)
            elif st["operation"] == "io.import_iaga2002":
                parts = [q.strip() for q in str(params["path"]).split(";") if q.strip()]
                params["path"] = ";".join(self.store_raw_file(raw_file_map[q]) if q in raw_file_map else q
                                          for q in parts)
            try:
                inputs = {slot: id_map[old] for slot, old in st["inputs"].items()}
            except KeyError as exc:
                raise ProjectError(f"Step {st['operation']} needs dataset {exc} that the recipe does not produce.")
            res = self.run(st["operation"], inputs, params)
            for old, new_ds, h in zip(st["outputs"], res.outputs, st.get("output_hashes", [None] * len(res.outputs))):
                id_map[old] = new_ds.id
                checks.append({"operation": st["operation"], "original": old, "replayed": new_ds.id,
                               "identical": (h is not None and new_ds.content_hash() == h)})
            if progress:
                progress((n + 1) / len(steps), st["operation"])
        return {"id_map": id_map, "checks": checks, "notes": notes,
                "all_identical": all(c["identical"] for c in checks) if checks else True}
