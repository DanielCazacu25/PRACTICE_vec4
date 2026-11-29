# BUG-003 — Phantom `out_valid` after reset release

| Field | Value |
|---|---|
| ID | BUG-003 |
| DUT | `vec4_dot_v2.v` (BUG-001 and BUG-002 fixed) |
| Block | Pipeline control (valid chain), reset logic |
| Severity | High — a false output transaction is presented to the consumer after a reset |
| Status | Reported to designer, waiting for fix |
| Found by | Daniel Cazacu (UVM testbench) |
| Date | 2026-11-28 |
| Reproduced by | `vec4_rst_test` (directed, seed-independent) |

## 1. Summary

If a valid transaction is inside the pipeline when `rst_n` is asserted, then at the **first clock
edge after reset release** the DUT raises `out_valid` for one cycle, with
`out_result = 0`, `out_tag = 0`, `out_sat = 0`, although no transaction entered the DUT in the
previous 3 cycles. If the pipeline is empty when the reset arrives, no phantom output appears.
Right after the first reset of the simulation, `out_valid` is X.

```
reset while a transaction is in flight  →  1 extra output (0, tag 0, sat 0) one cycle after release
reset with an empty pipeline           →  no extra output
first reset of the simulation           →  out_valid = X after reset
```

The real transactions sent after the reset come out on time and with the correct tags.
Only the extra output is wrong.

## 2. Specification reminder

- Latency 3 cycles: a transaction captured at edge *n* appears at the outputs after edge *n + 2*
  (three register stages: capture, adder level 1, final add / round / saturate).
- `out_valid` must be 1 only for transactions that entered with `in_valid = 1` three cycles
  earlier.
- Asynchronous active-low reset: transactions in flight are discarded; after reset release,
  `out_valid` must stay 0 until the first new transaction has crossed the pipeline (3 cycles).

## 3. How it was found and isolated

### 3.1 First observations (random base test, with BUG-001 present)

From the very first run, the random test showed, besides the datapath errors:

- assertion **A4** (`out_valid` during the 3 cycles after reset release);
- **A6** (`out_valid` is X/Z after reset) at 55 ns, right after the initial reset;
- tag mismatches (`expected tag : n+1 | DUT tag : n`) in chains after a reset;
- `queue is empty when trying to read!` in the scoreboard.

**First impression:** "`out_valid` does not follow the 3-cycle pipeline." These symptoms only
appeared in tests with resets (the directed tests without reset showed no tag errors), so they were
set aside until the datapath bugs were fixed.

### 3.2 Random base test after the BUG-001 and BUG-002 fixes

All directed tests (`vec4_neg_test`, `vec4_sat_test`, `vec4_satflag_test`) passed. The base test
still reported 122 UVM errors plus A4/A6. Every remaining error was tied to a reset; there was no
`result` or `sat` error without a `tag` error in the same transaction.

Following one reset event (around 3845 ns) in order:

| Time | Event |
|---|---|
| 3855 | **A4**; the DUT outputs `result 0, tag 0, sat 0`, compared against the item with `tag 3` |
| 3875 | `expected tag : 4 \| DUT tag : 3` |
| 3885 … 4135 | `expected n+1 \| DUT n` on every transaction (off by exactly one) |
| 4155 | `queue is empty`: the DUT produces one more output, but no expectation is left |

The tags and results coming out of the DUT were in the right order; every "wrong" value was the
correct value of the previous transaction. The whole cascade came from **one extra output right
after the reset**, which consumed an expectation in the in-order scoreboard. Events where the queue
was empty at that moment showed only A4 followed directly by `queue is empty`.

### 3.3 Two competing hypotheses

| | "Reset drives `out_valid` wrongly" | "A valid stage is not cleared by reset" |
|---|---|---|
| reset during back-to-back traffic | extra output | extra output |
| reset after ≥ 4 idle cycles (empty pipeline) | extra output | **no** extra output |
| value right after the very first reset | 0 or 1 | **X** (register never initialised) |

A6 at 55 ns already pointed to the second hypothesis (an actively driven signal would not be X).
A directed test was written to check the second row.

### 3.4 Testbench changes needed for the directed test

The driver executes an item in the order `reset (if random_reset) → delay cycles → transaction`,
so the reset always comes one cycle after the previous transaction, and `delay` (2 bits, max 3)
is applied after the reset. Neither could empty the pipeline before a reset. Changes:

- `vec4_wr_itm`: new non-random field `before_reset` (default 0), so the random tests are unchanged.
- `vec4_drv`: at the start of `drv_task`, `before_reset` idle cycles (`in_valid = 0`, random data)
  **before** the reset block.
- The existing tests (`neg`, `sat`, `satflag`) were rerun after the change: still 0 errors.

### 3.5 Directed reset test (`vec4_rst_test`)

Ruler stimulus: `in_a = 64` on all lanes, so `out_result = in_b` and every output identifies its
transaction. Order of items (unique `in_b` values):

```
1, 2, 3, [reset, pipeline full] 11, 4, 5, 6, [5 idle cycles, reset] 12, 7, 8, 9
```

Waveform (clock edges at …5 ns):

| Interval | Input | Output |
|---|---|---|
| ~75 ns | — | short `out_valid` pulse: transaction 1 leaving the pipeline, cut by the reset (correctly lost) |
| ~77–115 ns | reset active | `out_valid = 0` |
| 115–125 ns | `in_b = 11`, driven together with the `rst_n` rise, captured at 125 | — |
| 125–135 ns | `in_b = 4` | **`out_valid = 1`, `result 0`, `tag 0`** → phantom |
| 135–145 ns | `in_b = 5` | `out_valid = 0` |
| 145–185 ns | — | `11 (tag 3)`, `4`, `5`, `6`, on time |

Log:

| Time (sample) | Message | Meaning |
|---|---|---|
| 55 ns | A4, A6 | first reset of the simulation: `out_valid` is X |
| 135 ns | `expected 11 \| DUT 0`, `tag 3 \| 0`, A4 | phantom output takes the expectation of 11 |
| 155 / 165 / 175 ns | `expected 4 \| DUT 11`, `5 \| 4`, `6 \| 5` (+ tags) | off-by-one in the scoreboard |
| 185 ns | `queue is empty` | the real 6 has no expectation left |
| after the 2nd reset | — | **no errors**: 12, 7, 8, 9 pass |

**Conclusion:** the extra output appears only when the pipeline holds a valid transaction at
reset time, exactly one cycle after release, with all data fields at their reset value.
The second hypothesis holds.

## 4. Root-cause hypothesis (not confirmed by the designer)

The valid register of the pipeline stage just before the output stage is **not in the reset
branch**:

- it keeps the value it had when the reset arrived (1 if a transaction was there), and passes it
  to `out_valid` at the first edge after release;
- the data and tag registers next to it are reset, so the phantom carries `0, tag 0, sat 0`;
- at the start of the simulation it has never been assigned, so `out_valid` is X after the
  first reset (A6);
- the phantom appears exactly one cycle after release, so the stage is the last one before the
  output.

Optional extra check (not run yet): `before_reset = 1` vs `before_reset = 2` would show the exact
stage that keeps its valid bit (phantom with 1, none with 2).

## 5. Impact

- Any consumer of the DUT receives a false result (0, tag 0) after a reset that interrupts
  traffic. A FIFO or accumulator downstream would store or use it as real data.
- A consumer that matches outputs to requests in order (like the testbench scoreboard) stays
  misaligned until its queue drains, so every following result is attributed to the wrong request.
- `out_valid` is undefined (X) after power-up reset.

## 6. How to reproduce

Vivado/XSim, `-testplusarg UVM_TESTNAME=vec4_rst_test`. Directed and seed-independent.
Expected with the bug: A4/A6 at 55 ns, the phantom at 135 ns, 5 failing transactions,
no errors after the second reset.

## 7. What I thought at first vs. what it was

| Step | First interpretation | Actually |
|---|---|---|
| First run | "`out_valid` does not respect the 3-cycle latency" | the real outputs respect it; one extra output appears |
| After the datapath fixes | "the DUT stays one cycle behind after reset" | the DUT is on time; the scoreboard is off by one because of the extra output |
| Hypothesis | "reset sets `out_valid` to 1 on the next cycle" | a valid stage keeps its old value through reset (X at start, no phantom with an empty pipeline) |
| Waveform | "11 comes out only one cycle after its input" | the pulse one cycle after reset is the phantom; 11 comes out 3 cycles after capture |

**Lesson:** a single wrong event can produce dozens of errors in an in-order checker. Following
one event from start to end, and comparing "reset with full pipeline" against "reset with empty
pipeline", turned 122 errors into one bug.

## 8. After the fix

- Rerun `vec4_rst_test` (expected: no A4/A6, 0 failing transactions).
- Rerun all other tests, including the random base test, which should then pass.
