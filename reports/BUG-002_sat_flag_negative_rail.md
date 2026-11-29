# BUG-002 — `out_sat` is never set on negative saturation

| Field | Value |
|---|---|
| ID | BUG-002 |
| DUT | `vec4_dot_v1.v` (BUG-001 fixed) |
| Block | Stage 3, saturation logic |
| Severity | Medium — `out_result` is correct, but the overflow flag is lost on the negative rail |
| Status | Reported to designer, waiting for fix |
| Found by | Daniel Cazacu (UVM testbench) |
| Date | 2026-11-28 |
| Reproduced by | `vec4_satflag_test` (directed, seed-independent) |

## 1. Summary

When the rounded result falls below the Q8.8 range (`R < −32768`), the DUT correctly clamps
`out_result` to −32768 (`0x8000`), but `out_sat` stays **0** instead of 1.
Positive saturation (`R > 32767`) sets `out_sat` correctly, and all non-saturating results
(including negative ones at the boundary) have `out_sat = 0` as expected.

```
R < −32768   →  out_result = −32768 (correct),  out_sat = 0 (expected 1)
```

## 2. Specification reminder

- `R = (S + 128) >>> 8`, where `S = Σ in_a[i]·in_b[i]`.
- If `R > 32767`: `out_result = 32767`, `out_sat = 1`.
- If `R < −32768`: `out_result = −32768`, `out_sat = 1`.
- Otherwise: `out_result = R[15:0]`, `out_sat = 0`.

Saturation thresholds on the sum, after the `+128` rounding and the floor shift:

- positive rail: saturates when `S ≥ 8 388 480` (`R ≥ 32768`);
- negative rail: saturates when `S ≤ −8 388 737` (`R ≤ −32769`).

## 3. How it was found and isolated

### 3.1 First suspicion — masked by BUG-001

During the BUG-001 investigation, every case where the DUT clamped to −32768
(e.g. `−1449 × −1449` on all lanes) showed `out_sat = 0`. At that point the clamp itself came from
the wrong lane-3 product, so the flag could not be judged on its own. It was noted as a separate
suspicion (BUG-001, section 7.1) and left for after the fix.

### 3.2 Base random test after the BUG-001 fix

`vec4_neg_test` and the ruler sweep in `vec4_sat_test` passed with 0 errors. The random base test
(`vec4_test`, 921 transactions) still failed. Grouping the 627 errors by type:

| Error type | Count | Observation |
|---|---|---|
| `sat` | 442 | **all** of the form `expected 1 \| DUT 0`; in 399 of them `result` matched |
| `tag` | 93 | almost all right after a random reset |
| `result` | 64 | **all 64** in the same transaction as a `tag` error |
| A4 | 31 | after reset |
| `queue is empty` | 28 | after reset |

The `result` errors come in swapped pairs (`expected 32767 | DUT −32768`, then the reverse on the
next transaction): the scoreboard compares against the wrong expected item after a reset shifts
the pairing. They belong to the reset problem, not to the datapath (see section 7).

The `sat` errors were all of one kind: correct clamped value, missing flag. No error of the form
`expected 0 | DUT 1` appeared, so the DUT never raises the flag where it should not.

The ruler sweep in `vec4_sat_test` could not catch this: with `in_a = 64` on all lanes the output
equals `in_b`, so it never leaves the range and never exercises the flag.

### 3.3 Directed saturation-flag test (`vec4_satflag_test`)

Same value on all four lanes, chosen around both thresholds, plus the extremes. Cross product of

- `in_a ∈ {−32768, −8193, −8192, −8160, −8159, 8159, 8160, 8192, 8193}`
- `in_b ∈ {256, −256, 257, −257, 32767, −32768}`

→ 54 transactions covering both rails, all sign combinations, and the values just inside and just
outside each threshold. Key boundary pairs:

| `in_a` (all lanes) | `in_b` (all lanes) | R | Expected |
|---|---|---|---|
| 8159 | 257 | 32763 | 32763, sat 0 |
| 8160 | 257 | 32768 | 32767, sat 1 |
| −8192 | 256 | −32768 | −32768, sat 0 |
| −8193 | 256 | −32772 | −32768, sat 1 |
| −32768 | −32768 | — | 32767, sat 1 |
| −32768 | 32767 | — | −32768, sat 1 |

Result: **17 errors out of 54**, all `expected sat : 1 | DUT sat : 0`, no `result` errors.

| Case | Transactions | Errors |
|---|---|---|
| saturation to 32767 | 21 | 0 |
| saturation to −32768 | 17 | **17** |
| no saturation (8 positive, 8 negative, incl. both boundaries) | 16 | 0 |

The error timestamps (95, 115, 375, 455, 475, 495, 735, 755, 815, 835, 855, 875, 895, 1095, 1115,
1135, 1155 ns) match exactly the 17 transactions that should saturate to −32768. In the waveform:
at 95 ns `out_result = −32768` with `out_sat = 0`; at 105 ns `out_result = 32767` with
`out_sat = 1`.

The 8 negative non-saturating results (−32768, −32767, −32763, −32640, −32636) all had
`out_sat = 0`, which is correct. So the flag is not inverted on the negative side, it is simply
never set there.

## 4. Root-cause hypothesis (not confirmed by the designer)

The value comparisons are correct (the boundary cases at exactly −32768 and 32763/32768 behave as
specified, and the clamped value is right), so the problem is limited to the flag assignment in
the negative-saturation branch: it most likely assigns `out_sat <= 0` instead of `1`
(e.g. a copy of the "no saturation" branch).

## 5. Impact

- Any transaction whose result underflows below −32768 loses its overflow indication. A consumer
  relying on `out_sat` cannot tell a real −32768 from a clamped one.
- With random stimulus this is the most frequent error after the BUG-001 fix
  (442 of 921 transactions in the base test).

## 6. How to reproduce

Vivado/XSim, test selected with `-testplusarg UVM_TESTNAME=vec4_satflag_test`.
Directed and seed-independent. Expected: 17 `sat` errors, 0 `result` errors, 54 transactions.

## 7. Related observations (separate from this bug)

Reset-related symptoms in the random base test: A4 (`out_valid` within 3 cycles after reset
release), shifted tags after a reset, `queue is empty`, and the 64 `result` errors that always come
together with a `tag` error. Not investigated yet; to be isolated with a dedicated reset-in-traffic
test.

## 8. What I thought at first vs. what it was

| Step | First interpretation | Actually |
|---|---|---|
| First run (BUG-001 still present) | "the saturation is inverted" | two bugs mixed together: wrong lane-3 product + missing flag on the negative rail |
| After BUG-001 fix | "the flag is wrong when one operand is negative" | the condition depends on the result (`R < −32768`), not on the operand signs |
| Directed test | "the flag is inverted on the negative side" | not inverted: negative non-saturating results correctly have `sat = 0`; the flag is just never 1 there |

**Lesson:** a test that passes does not prove a feature works if the test never exercises it
(the ruler sweep never saturated). Saturation needs its own directed test with values on both
sides of each threshold.

## 9. After the fix

- Rerun `vec4_satflag_test` (expected 0 errors), plus `vec4_sat_test`, `vec4_neg_test` and the base
  random test.
- In the base test, the remaining errors should then be only the reset-related ones.
