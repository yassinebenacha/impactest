# Example: run `impactest select` end to end

`sample_repo/` is a tiny Python project:

- `shop/pricing.py` has `apply_discount()`.
- `shop/cart.py` imports `shop.pricing`.
- `shop/shipping.py` is independent of both.
- `tests/` has one test file per module.

`change.diff` is a real `git diff` that edits `shop/pricing.py`. Paths in it are
relative to `sample_repo/`.

From the root of this repository, after installing impactest:

```bash
impactest select --root examples/sample_repo --diff-file examples/change.diff --explain
```

Output:

```text
selected 2 test file(s):
  tests/test_cart.py
      - imports shop/pricing.py (transitively)
  tests/test_pricing.py
      - imports shop/pricing.py (transitively)
```

`test_shipping.py` is skipped because nothing it imports changed.

Two more cases to try:

```bash
# A change to the independent module selects only its own test.
impactest select --root examples/sample_repo --files shop/shipping.py

# A data file the import graph cannot follow widens to a full run (safe fallback).
impactest select --root examples/sample_repo --files shop/rates.json
```

To run the selected tests themselves:

```bash
cd examples/sample_repo
pytest $(impactest select --diff-file ../change.diff --format pytest)
```
