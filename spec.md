# vec4_dot — specification

A pipelined unit that computes the **dot product** of two 4-element vectors in fixed point. It is the basic operation of a vertex shader: transforming a 3D point with a 4×4 matrix means four such dot products.

> **Rules of the game:** treat the DUT as a **black box**. Work only from this specification and the ports. Do not read the RTL to look for bugs: **a few bugs** are hidden in the RTL, and the goal is for the testbench to find them.

> *This is an English translation. The original specification, used during the bug hunt, is [`spec_ro.md`](spec_ro.md).*

---

## 1. Ports

| Port | Direction | Width | Description |
|---|---|---|---|
| `clk` | in | 1 | Clock. Everything is sampled on the rising edge |
| `rst_n` | in | 1 | **Asynchronous** reset, active **low** |
| `in_valid` | in | 1 | The input is valid in this cycle |
| `in_tag` | in | 4 | Transaction identifier, passed unchanged to the output |
| `in_a` | in | 64 | Vector A = `{a3, a2, a1, a0}`, each element on 16 bits |
| `in_b` | in | 64 | Vector B = `{b3, b2, b1, b0}`, each element on 16 bits |
| `out_valid` | out | 1 | The result is valid in this cycle |
| `out_tag` | out | 4 | The `in_tag` of the transaction the result belongs to |
| `out_result` | out | 16 | The result, in Q8.8 format |
| `out_sat` | out | 1 | 1 if the result was saturated (see section 4) |

There is no backpressure: the DUT accepts a new transaction **every cycle**.

## 2. Number format: signed Q8.8

Each element is a 16-bit number in **two's complement**, with **8 fractional bits**:

```
value = (the 16-bit signed integer) / 256
```

| Hex code | Value |
|---|---|
| `0x0100` | 1.0 |
| `0x0080` | 0.5 |
| `0xFF00` | −1.0 |
| `0x7FFF` | 127.99609375 (maximum) |
| `0x8000` | −128.0 (minimum) |

## 3. Function

```
S = a0·b0 + a1·b1 + a2·b2 + a3·b3        (computed exactly, without loss)
R = round(S) to 8 fractional bits
```

**Rounding:** *round half up*. If S is represented with 16 fractional bits:

```
R_integer = floor( (S_integer + 128) / 256 )
```

(i.e. add 128, then shift arithmetically right by 8 bits)

## 4. Saturation

If R does not fit in Q8.8:

| Condition | `out_result` | `out_sat` |
|---|---|---|
| R > 127.99609375 (code > 32767) | `0x7FFF` | **1** |
| R < −128.0 (code < −32768) | `0x8000` | **1** |
| otherwise | R | 0 |

## 5. Timing

- **Latency: exactly 3 cycles.** If `in_valid` = 1 at edge N, then `out_valid` = 1 at edge N + 3, with the result of that transaction.
- **Throughput: one transaction per cycle.** Transactions on consecutive cycles give results on consecutive cycles, in the same order.
- `out_tag` is equal to the `in_tag` of the transaction from edge N.
- When `out_valid` = 0, the values of `out_result`, `out_tag` and `out_sat` do not matter.

```
cycle     :  0    1    2    3    4    5
in_valid  :  1    1    0    1    0    0
in_tag    :  A    B    -    C    -    -
out_valid :  0    0    0    1    1    0    1
out_tag   :            -    A    B    -    C
```

Internal structure, for orientation only (it does not have to be verified directly):

```
Stage 1: 4 multiplications in parallel
Stage 2: (p0 + p1), (p2 + p3)
Stage 3: final sum, rounding, saturation → output registers
```

## 6. Reset

- `rst_n` = 0 brings `out_valid` to 0 **immediately** (asynchronously). Any transaction in the pipeline at that moment is **dropped**: it must not appear at the output.
- After reset is released, `out_valid` must stay 0 until the first result of a transaction sent **after** the reset.
- `out_valid` must never be X or Z after reset is released.

---

## 7. What your environment must contain (checklist)

**Components**

- [ ] Input agent (driver + monitor) and output monitor
- [ ] Scoreboard with a **reference model** in SystemVerilog. Watch the width of intermediate values and the sign
- [ ] Input ↔ output matching: by `tag` or through a queue, taking the latency into account
- [ ] A check that no transaction is left without a result at the end

**Assertions (SVA)**

- [ ] The fixed 3-cycle latency
- [ ] `out_tag` matches the `in_tag` from 3 cycles earlier
- [ ] `out_valid` never X/Z after reset

**Coverage**

- [ ] The sign of each element (positive / negative / zero), **on every position** 0–3
- [ ] Positive saturation and negative saturation
- [ ] Extreme values (`0x7FFF`, `0x8000`)
- [ ] Consecutive (back-to-back) transactions and transactions with gaps
- [ ] Reset while the pipeline holds transactions

**Tests**

- [ ] A few directed tests with hand-computed results (for example, from the table in section 2)
- [ ] A constrained-random test, with distributions that also reach the corners, not just small values
- [ ] A test with reset in the middle of traffic

At the end, write down for each bug found: the **symptom**, the **test that caught it** and **what you initially thought it was**.