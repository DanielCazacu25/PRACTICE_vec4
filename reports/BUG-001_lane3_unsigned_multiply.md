# BUG-001 — Lane 3 multiplies operands as unsigned

| Field | Value |
|---|---|
| ID | BUG-001 |
| DUT | `vec4_dot.v` (original RTL) |
| Block | Multiplier stage, lane 3 (`in_a[3] × in_b[3]`) |
| Severity | High — silent wrong result for any negative operand on lane 3 |
| Status | Reported to designer, waiting for fix |
| Found by | Daniel Cazacu (UVM testbench) |
| Date | 2026-11-28 |
| Reproduced by | `vec4_neg_test`, `vec4_sat_test` (directed, seed-independent) |

## 1. Summary

When `in_a[3]` or `in_b[3]` is negative, the result is too large by exactly
`256 × (the other lane-3 operand)`. If both lane-3 operands are negative, both terms are added.
Lanes 0–2 are correct. Saturation is then applied to the wrong value, so the error often shows up as
a clamp to the wrong rail.

```
R_DUT = R_expected + 256·in_b[3]·[in_a[3] < 0] + 256·in_a[3]·[in_b[3] < 0]     (then saturation)
```

## 2. Specification reminder

- Operands: Q8.8 signed, 16 bits (code = value × 256), range −32768 … 32767.
- `S = Σ in_a[i]·in_b[i]` (i = 0…3), full precision.
- `R = (S + 128) >>> 8` (round half up, arithmetic shift = floor for negatives).
- If `R > 32767` or `R < −32768`: clamp and set `out_sat = 1`.
- Latency 3 cycles, one transaction per cycle.

## 3. How it was found and isolated

### 3.1 First run — random base test (`vec4_test`)

The first random regression produced many scoreboard errors at once:

- wrong `out_result` values, many of them clamped to the opposite rail
  (e.g. `expected sat: 1 | DUT sat: 0` and the reverse);
- assertion A4 (`out_valid` within 3 cycles after reset release) and tag mismatches
  after random resets;
- A6 (`out_valid` X/Z after reset).

**First impression:** "the saturation is inverted, `out_sat` is not connected, and `out_valid`
does not follow the 3-cycle pipeline." The reset/tag symptoms were set aside as a separate problem
(they only appear in tests with random reset), and the result errors were isolated first.

### 3.2 Directed saturation cases (`vec4_sat_test`, first version)

Same values on all four lanes, chosen around the saturation threshold (|a·b| ≈ 1449²):

| Inputs (all lanes) | Expected | DUT | Observation |
|---|---|---|---|
| `1449 × 1449` | 32767, sat 1 | 32767, sat 1 | positive × positive is correct |
| `−1449 × −1449` | 32767, sat 1 | −32768, sat 0 | wrong sign and wrong flag |
| `−1449 × 1449` | −32768, sat 1 | 32767, sat 1 | wrong sign |
| `−1000 × 1000` | −15625, sat 0 | 32767, sat 1 | false saturation |

**Conclusion:** the product is correct only when both operands are positive. The bug is tied to
negative operands, not to saturation itself. The "inverted saturation" was a consequence.

### 3.3 "Ruler" sweep (`vec4_sat_test`, second version)

With `in_a = 64` on all lanes, `S = 4·64·in_b = 256·in_b`, so the ideal output equals `in_b`.
The DUT output then shows directly what the DUT does with each `in_b` value (and symmetrically
for `in_a`). 19 values were swept on each operand: 0, 1, −1, −100, ±1000, 8191, 8192, −8192, −8193,
16383, 16384, −16384, −16385, ±20000, 32767, −32767, −32768.

- All positive values: correct.
- Every negative value: `DUT = expected + 16384` (e.g. `in_b = −1000 → 15384`,
  `in_b = −16385 → −1`).
- With `in_a = 50`, `in_b = −1000`: expected −781, DUT **12019**. The difference
  (12800 for `in_a = 50`, 16384 for `in_a = 64`) divided by `in_a` is always **256** →
  the error is an additive term `256 × other operand`.

Hypotheses rejected at this step:

- *"The top bits of the operand are cleared"* — rejected by `−16385 → −1`.
- *"All operands are read as unsigned"* — predicted saturation (32767) for `a = 50, b = −1000`,
  but the DUT gave 12019.

### 3.4 Two negative operands (`vec4_neg_test`, all lanes equal)

| Inputs (all lanes) | Expected | DUT | Rule check |
|---|---|---|---|
| `(−1, −1)` | 0 | −512 | 0 − 256 − 256 |
| `(−1, −10)` | 0 | −2816 | 0 − 256 − 2560 |
| `(−1, −50)` | 1 | −13055 | 1 − 256 − 12800 |
| `(−1, −100)` | 2 | −25854 | 2 − 256 − 25600 |

**Conclusion:** when both operands are negative, both terms are added
(`256·a` and `256·b`). A term `256·a·b` was ruled out.

### 3.5 Single active lane (`vec4_neg_test`, final version)

All tests so far used the same value on all four lanes, so a per-lane bug could not be seen.
The sequence was changed so that each transaction drives one lane only (`k = 0…3`), with all
other lanes at 0. Pairs: `(−1, v)`, `(v, −1)`, `(1, v)`, `(v, 1)` for
`v ∈ {−1, −10, −50, −100, 10, 50, 100}` → 28 transactions per lane, 112 in total.

Prediction before the run: if every lane added its own error, the term would be
`256 / 4 = 64` per lane, so `(−1, 10)` on one lane would give 640.

Result:

- **Lanes 0, 1, 2: no errors** (84 transactions).
- **Lane 3: every pair with a negative operand fails**, the (+,+) pairs pass:

| Lane 3 inputs | Expected | DUT |
|---|---|---|
| `(−1, −1)` | 0 | −512 |
| `(−1, −10)` | 0 | −2816 |
| `(−1, −50)` | 0 | −13056 |
| `(−1, −100)` | 0 | −25856 |
| `(−1, 10)` | 0 | 2560 |
| `(−1, 50)` | 0 | 12800 |
| `(−1, 100)` | 0 | 25600 |
| `(1, −1)`, `(1, −10)`, `(1, −50)`, `(1, −100)` | 0 | 256 |
| `(−1, 1)`, `(−10, 1)`, `(−50, 1)`, `(−100, 1)` | 0 | 256 |
| `(1, 10)`, `(1, 50)`, `(1, 100)` | 0 | 0 (pass) |

The term is the full 256, not 64. This also explains the earlier tests: with all lanes equal,
only lane 3 contributed, so the error was `256 × operand` and not `4 × 256 × operand`.

(The active lane was read from the waveform: `in_a[3:0] = −1,0,0,0` is displayed MSB-first,
so the non-zero value is `in_a[3]`; the error block was also the last of the four lane blocks
in time, matching the loop order 0 → 3.)

## 4. Root-cause hypothesis (not confirmed by the designer)

**Lane 3 multiplies its operands as unsigned, and the 32-bit product is then added as signed.**

A negative 16-bit value `x` read as unsigned is `x + 2¹⁶`. For one negative operand:
`(x + 2¹⁶)·y = x·y + 2¹⁶·y`, and after `>>> 8` the extra term is exactly `256·y`.

Checks against measured data:

- `in_a = 50`, `in_b = −1000` on all lanes: lanes 0–2 give `3·(−50000) = −150000`;
  lane 3 gives `50 · 64536 = 3 226 800`. `S = 3 076 800`,
  `R = (3 076 800 + 128) >>> 8 = 12019`. **Matches the DUT.**
  (This case had rejected the "all lanes unsigned" hypothesis; with lane 3 only, it fits.)
- `(−1, −1)` on lane 3: `65535 · 65535 = 0xFFFE0001`. Kept on 32 bits and read as signed:
  −131071 (the `2³²` term is lost to the 32-bit width).
  `R = (−131071 + 128) >>> 8 = −512`. **Matches the DUT.**

Likely RTL cause: missing `$signed()` / unsigned declaration on the lane-3 operands or product.

## 5. Impact

- Any transaction with a negative operand on lane 3 gives a wrong `out_result`. With random
  stimulus this is roughly half of all transactions.
- Large errors push the value past the rails, so the result is clamped (often to the wrong
  rail) and `out_sat` is wrong as a consequence.
- The bug masks other checks on the saturation path (see 7.1).

## 6. How to reproduce

Vivado/XSim, `run_test()` left empty, test selected with `-testplusarg UVM_TESTNAME=<test>`.

| Test | What it shows |
|---|---|
| `vec4_neg_test` | single active lane, small values; errors only on lane 3 |
| `vec4_sat_test` | ruler sweep with `in_a = 64` / `in_b = 64`; every negative value is off by +16384 |

Both tests are directed and do not depend on the seed.

## 7. Related observations (separate from this bug)

### 7.1 `out_sat` at the negative rail — suspected, masked by BUG-001

In the cases where the DUT clamped to −32768 (e.g. `−1449 × −1449`), `out_sat` stayed 0.
This may be a second bug, but it cannot be separated from BUG-001 yet. To be re-checked after the
fix with `1449 × −1449` on all lanes (expected −32768, `out_sat = 1`).

### 7.2 Reset-related symptoms — not investigated yet

A4 (`out_valid` within 3 cycles after reset release), shifted tags after a reset,
`queue is empty` in the scoreboard, and A6 (`out_valid` X/Z right after reset). They appear only
in tests with random reset; tests without reset show no tag errors. To be isolated with a
dedicated reset-in-traffic test.

## 8. What I thought at first vs. what it was

| Step | First interpretation | Actually |
|---|---|---|
| First run | saturation inverted, `out_sat` not wired | consequence of a wrong product for negative operands |
| Ruler sweep | "the sign bit / top bits are lost" | additive term `256 × other operand` |
| `a = 50, b = −1000` | "operands read as unsigned" → rejected | correct, but only on lane 3 |
| Two negatives | "maybe a `256·a·b` term" | two separate terms `256·a + 256·b` |
| Single lane | expected 64 per lane (error spread over lanes) | 256 on lane 3 only |

**Lesson:** directed tests with the same value on every lane are good for finding the rule, but they
hide lane-specific bugs. The single-active-lane test should come right after the first
reproduction.

## 9. After the fix

- Rerun `vec4_neg_test`, `vec4_sat_test` and the base random test.
- Check 7.1 with `1449 × −1449` (expected −32768, `out_sat = 1`).
