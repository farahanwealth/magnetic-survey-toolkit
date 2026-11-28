# Contributing

Thank you for helping. This project values **scientific correctness over feature
count**. Please read this before opening a pull request.

## Ground rules

1. **Traceable science.** Every algorithm needs a published or authoritative basis.
   Add it to `src/magsurvey/references.py` (with an honest `verified` status) and
   cite it in the operation's `references`.
2. **Validation, not just execution.** A new method needs at least one test against
   an analytical solution, a published benchmark or an independent implementation.
   State the tolerance and why it is appropriate (see `docs/VALIDATION.md`).
   "It runs without error" is not validation.
3. **Never mutate inputs.** Operations return new datasets; raw data are immutable.
4. **Declare, don't assume.** Missing CRS, units, time zone or field kind must raise
   `MetadataError`, never be guessed silently.
5. **Expose limitations.** Use `ctx.warn(...)` for instabilities, extrapolation and
   edge effects; describe assumptions in the operation `description`.
6. **No placeholders.** Do not add GUI controls or operations that are not fully
   implemented and tested.
7. **Version operations.** If an operation's numerical output changes for the same
   parameters, bump its `version`, so replayed recipes can flag the difference.

## Adding an operation

1. Implement the numerical function as a plain NumPy function in the relevant
   subpackage (`transforms/`, `corrections/`, ...), with a docstring that gives the
   principle, the equations, the assumptions and the units.
2. Register it in `src/magsurvey/ops.py` with `@operation(...)`: typed `Param`s,
   preconditions (field kind, CRS), and outputs with correct metadata.
3. Add tests in `tests/`. The GUI picks it up automatically.

## Development setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[gui,geo,dev]"
pytest                    # full suite; oracle tests need harmonica and ppigrf
```

GUI tests run headless (`QT_QPA_PLATFORM=offscreen`).

## Style

Type hints, small functions, NumPy-style docstrings, British or American spelling
consistently within a file. Run the full test suite before submitting.

## Reporting scientific problems

Use the "Scientific issue" template. Include the data (or a synthetic reproduction),
the parameters, the expected result and the reference that supports it.
