# vec4_dot Bug Hunt — UVM Verification of a Pipelined Fixed-Point Dot-Product Unit

This project is a **bug hunt**: a small pipelined datapath was delivered with bugs hidden in its RTL, and the task was to find them with a UVM testbench, treating the DUT strictly as a **black box** — only the specification and the ports were used, never the RTL.

The DUT computes the dot product of two 4-element vectors in signed Q8.8 fixed point, with rounding, saturation, a fixed 3-cycle latency and an asynchronous reset. It is the basic operation of a vertex shader: transforming a 3D point with a 4×4 matrix is four such dot products.

Outcome:

- **3 DUT bugs found, isolated and reported** — one in the datapath, one in the saturation flag, one in the reset logic. Each has a full bug report in `reports/`.
- **2 testbench/tool issues found through coverage** — the constrained-random stimulus was silently not following its intended distribution.
- **Regression script** with per-run coverage databases merged into a single report: all tests pass, **100% merged functional coverage**.
- **Mutation testing** of the new reset assertions on a deliberately broken DUT.

Compared with the earlier projects ([ALU](https://github.com/DanielCazacu25/UVM_based_ALU_testbench), [async FIFO](https://github.com/DanielCazacu25/UVM_Based_Async_FIFO_Testbench), [AXI4-Lite](https://github.com/DanielCazacu25/UVM_Based_AXI4_Lite_Testbench)), the focus here is less on the environment architecture and more on the **debugging process**: going from hundreds of scoreboard errors to a precise, reproducible rule for each bug, using directed tests designed to separate hypotheses.

## Design Under Test (DUT)

> **Note on authorship:** the RTL in `Design/` was written by an AI assistant (Claude) acting as the *designer*, with bugs hidden in it on purpose. I worked only from the specification and never read the RTL while hunting. After each bug report, the "designer" delivered a fixed version (`v1`, `v2`, `v3`) without explaining the change. Everything on the verification side is my own work: the UVM environment, the directed tests, the assertions, the coverage, the regression script and the investigation described below. The bug reports in `reports/` were written up with the help of the AI assistant from my investigation notes and data.

### Ports

| Port | Dir | Width | Description |
|---|---|---|---|
| `clk` | in | 1 | Clock, everything sampled on the rising edge |
| `rst_n` | in | 1 | **Asynchronous**, active-low reset |
| `in_valid` | in | 1 | Input valid in this cycle |
| `in_tag` | in | 4 | Transaction ID, passed through unchanged |
| `in_a` / `in_b` | in | 64 | Vectors `{x3, x2, x1, x0}`, 16 bits per element |
| `out_valid` | out | 1 | Result valid in this cycle |
| `out_tag` | out | 4 | `in_tag` of the transaction the result belongs to |
| `out_result` | out | 16 | Result in Q8.8 |
| `out_sat` | out | 1 | 1 if the result was saturated |

There is no backpressure: a new transaction can be accepted every cycle.

### Function

Each element is a signed Q8.8 number (16-bit two's complement, 8 fractional bits, value = code / 256, range −128.0 … +127.996).

```
S = a0·b0 + a1·b1 + a2·b2 + a3·b3          (exact, 16 fractional bits)
R = (S + 128) >>> 8                        (round half up, back to 8 fractional bits)
```

The arithmetic shift is a floor, so for negative values the rounding goes toward −∞ (e.g. −32805.5 → −32806).

| Condition | `out_result` | `out_sat` |
|---|---|---|
| R > 32767 | `0x7FFF` | 1 |
| R < −32768 | `0x8000` | 1 |
| otherwise | R | 0 |

### Timing and reset

- **Latency exactly 3 cycles**, throughput 1 transaction per cycle, results in order. `out_tag` equals the `in_tag` of 3 cycles earlier.
- `rst_n = 0` clears `out_valid` **immediately** (asynchronously). Transactions in flight are dropped and must never appear at the output.
- After reset release, `out_valid` stays 0 until the first result of a transaction sent after the reset, and is never X/Z.

## Verification architecture

```
                 ┌──────────────── vec4_env ────────────────┐
  sequence ──►   │ wr_agn: sequencer → driver ──► DUT        │
                 │         wr_mon ──┬──► scoreboard ◄── rd_mon (rd_agn, passive)
                 │                  └──► wr_cov       rd_cov ◄┘
                 └───────────────────────────────────────────┘
                 vec4_sva bound to the DUT (bind, no RTL change)
```

- **Write agent** (`vec4_wr_agn`): sequencer, driver and input monitor.
- **Read agent** (`vec4_rd_agn`): passive, only the output monitor. It publishes an item for every cycle with `out_valid = 1`.
- **Scoreboard** with an in-order expectation queue and a SystemVerilog reference model.
- **Coverage**: two `uvm_subscriber`s, one on the input side, one on the output side.
- **Assertions**: `vec4_sva.sv`, attached with `bind`.
- **Interface** with two clocking blocks: `drv_cb` (driver) and `mon_cb` (monitors). `rst_n` is *not* in `drv_cb`: it is driven directly through the `DRIVER` modport, because an asynchronous reset must be able to arrive in the middle of a cycle (see *Asynchronous reset*).

Analysis ports are checked in `end_of_elaboration_phase`: a monitor port with no subscriber stops the simulation with `uvm_fatal` (lesson carried over from the AXI4-Lite project, where an unconnected port failed silently).

### Driver

For each item the driver executes, in order:

1. `before_reset` idle cycles (`in_valid = 0`, random data on the bus) — a non-random field, 0 by default, used by the reset test to empty the pipeline before a reset;
2. a reset, if `random_reset = 1`;
3. `delay` idle cycles (0–3, 65% back-to-back);
4. the transaction itself, with a tag generated by a 4-bit counter (wraps 15 → 0).

During idle cycles the driver puts random values on `in_a` / `in_b`, so the DUT is also exercised with garbage while `in_valid = 0`.

**Asynchronous reset.** `rst_n` falls at a random offset of 1–9 ns after a clock edge (period 10 ns), i.e. in the middle of the cycle, and rises 1 ns after an edge, so the release never coincides with a clock edge (which would be a recovery-time race in simulation).

### Scoreboard and reference model

- On every input transaction, `vec4_ref_model::vec4_reference` computes the expected result: 34-bit signed sum of the four products, `(S + 128) >>> 8`, saturation. The expected tag is the input tag.
- On every output, the head of the queue is popped and `out_result`, `out_tag` and `out_sat` are compared with `!==` (so X/Z cannot pass).
- On reset, the input monitor publishes a reset item; the scoreboard drops the queue and counts the dropped expectations (`flushed`).
- In `check_phase`, a non-empty queue is an error and the leftover expectations are listed.
- The summary reports `compared + flushed`, which must equal the number of transactions sent — a transaction lost for any reason other than a reset shows up as a mismatch.

The scoreboard counts **failing transactions**, not error messages: a transaction with both a wrong result and a wrong tag counts once.

### Stimulus distribution

The intended distribution per element is: 5% −32768, 5% 32767, 10% zero, 30% small negative `[−128:−1]`, 30% small positive `[1:127]`, 10% large negative, 10% large positive.

It is **not** implemented with `dist` on the values, because XSim does not apply it (see *Testbench issues found through coverage*). Instead, `pre_randomize()` picks a value class per element with `$urandom_range` and the class weights, and the constraint maps each class to its value or range with implications:

```systemverilog
(a_sel[i] == 0) -> (in_a[i] == -32768);
(a_sel[i] == 3) -> (in_a[i] inside {[-128:-1]});
...
```

Within a class the value is uniform. Directed sequences assign values directly and do not call `randomize()`, so they are unaffected.

## Tests

| Test | Kind | Transactions | What it checks |
|---|---|---|---|
| `vec4_test` | constrained random | 1000 | Everything, with random delays and ~5% random resets |
| `vec4_sat_test` | directed | 38 | "Ruler" sweep: `in_a = 64` on all lanes, so `out_result = in_b`; 19 values on `in_b`, then the same on `in_a` |
| `vec4_neg_test` | directed | 112 | One active lane at a time (lanes 0–3, others 0), pairs `(±1, v)` and `(v, ±1)` with small positive and negative `v` |
| `vec4_satflag_test` | directed | 54 | Values just inside and just outside both saturation thresholds, all sign combinations, plus extremes |
| `vec4_rst_test` | directed | 12 | Reset with a full pipeline vs. reset after 5 idle cycles (empty pipeline), unique values so every output identifies its transaction |

Directed tests extend `vec4_test` and only replace the sequence through a factory override (`set_type_override_by_type`), so the environment is identical in all tests.

Saturation thresholds used by `vec4_satflag_test` (from the `+128` and the floor shift):

- positive rail saturates when `S ≥ 8 388 480` — e.g. `8160 × 257` on all lanes gives exactly `R = 32768`;
- negative rail saturates when `S ≤ −8 388 737` — e.g. `−8192 × 256` on all lanes gives exactly `R = −32768` (fits, `sat = 0`), `−8193 × 256` saturates.

## SystemVerilog Assertions

`Testbench/vec4_sva.sv`, bound to `vec4_dot`. Every message starts with `[SVA]`, so the regression script can find and count them.

| ID | Kind | Check |
|---|---|---|
| A1 | concurrent | `out_valid = 0` at every clock edge while `rst_n = 0` |
| A2 | concurrent | `in_valid` → `out_valid` exactly 3 cycles later |
| A3 | concurrent | no `in_valid` → no `out_valid` 3 cycles later |
| A4 | concurrent | no `out_valid` during the 3 cycles after reset release |
| A5 | concurrent | `out_tag` equals `in_tag` from 3 cycles earlier |
| A6 | concurrent | `out_valid` never X/Z outside reset |
| A7–A10 | immediate, on `negedge rst_n` | 1 ps after reset assertion, `out_valid`, `out_sat`, `out_tag`, `out_result` are already 0 |

A7–A10 check the **moment** of reset (asynchronous behaviour), A1 checks the **whole duration**. They are complementary: a DUT with a synchronous reset passes A1 but fails A7; a DUT that clears correctly but is re-validated by an un-reset stage during reset passes A7 but fails A1.

## Functional coverage

| Covergroup | Contents |
|---|---|
| `wr_cg` | Sign of each element (negative / zero / positive) **per lane**, crossed with the lane; extremes `0x7FFF` / `0x8000` for `a` and `b` |
| `gap_cg` | Idle cycles between transactions: 0 (back-to-back), 1, 2, 3, 4+ |
| `rd_cg` | `out_result` at the extremes × `out_sat` — including the boundary cases "exactly 32767 / −32768 **without** saturation" |

The boundary bins of `rd_cg` are practically unreachable by random stimulus and are hit by the directed tests (`64 × 32767` in `vec4_sat_test`, `−8192 × 256` in `vec4_satflag_test`). Coverage is therefore evaluated on the **merged** database of the whole regression, not per test.

## Bugs found

| ID | Symptom | Caught by | Report |
|---|---|---|---|
| BUG-001 | Wrong result whenever an operand on **lane 3** is negative: `R_DUT = R + 256·b3·[a3<0] + 256·a3·[b3<0]` | `vec4_sat_test` (ruler), isolated with the single-lane `vec4_neg_test` | [BUG-001](reports/BUG-001_lane3_unsigned_multiply.md) |
| BUG-002 | `out_sat` stays 0 when the result saturates to −32768 (value correctly clamped) | `vec4_satflag_test` (17/17 negative saturations) | [BUG-002](reports/BUG-002_sat_flag_negative_rail.md) |
| BUG-003 | One phantom `out_valid` (`result 0, tag 0`) right after reset release, if a transaction was in the pipeline when reset hit; `out_valid` X after power-up | A4/A6 and the scoreboard; isolated with `vec4_rst_test` | [BUG-003](reports/BUG-003_phantom_valid_after_reset.md) |

`Design/` keeps every version: `vec4_dot.v` (original, 3 bugs), `vec4_dot_v1.v` (BUG-001 fixed), `vec4_dot_v2.v` (+ BUG-002), `vec4_dot_v3.v` (all three fixed).

### BUG-001 — lane 3 multiplies as unsigned

The first random run produced hundreds of errors, many of them saturations on the wrong rail, which first looked like "inverted saturation and a disconnected `out_sat`".

The isolation went in steps, each one designed to separate hypotheses:

1. **Directed saturation cases** showed the product was correct only when both operands were positive, so the problem was tied to negative operands, not to saturation itself.
2. **Ruler sweep** (`in_a = 64` on all lanes ⇒ ideal output = `in_b`): every negative value came out exactly 16 384 too high. With `in_a = 50`, the error was 12 800. Dividing by `in_a` gave 256 both times, so the error is an additive term `256 × other operand`.
3. **Two negative operands** showed two separate terms (`256·a + 256·b`), not a `256·a·b` term.
4. **Single active lane** — the key step: errors appeared only on lane 3, and the term was the full 256, not 256/4. With all lanes equal, only lane 3 had been contributing all along.

Hypothesis, confirmed on the measured data: a negative 16-bit value read as unsigned is `x + 2¹⁶`, and `(x + 2¹⁶)·y = x·y + 2¹⁶·y`, which after `>>> 8` is exactly `+256·y`. It reproduces both the earlier "unexplained" value (`50 × −1000` → 12019) and the two-negative case (the `2³²` term is lost to the 32-bit product).

**Lesson:** tests with the same value on every lane are good for finding the rule but hide lane-specific bugs. A single-lane test should come right after the first reproduction.

### BUG-002 — no `out_sat` on negative saturation

Suspected during BUG-001 but masked by it. After the fix, all 442 remaining `sat` errors in the random test were `expected 1 | DUT 0`, with the result value correct. The existing ruler test passed only because **it never saturates**. A dedicated test around both thresholds showed 17/17 failures on negative saturation, 0/21 on positive saturation, and 0/16 on non-saturating values — including the negative ones, so the flag is not *inverted*, it is simply never set on the negative rail.

**Lesson:** a passing test proves nothing about a feature it never exercises.

### BUG-003 — phantom valid after reset

After the datapath fixes, 122 errors remained, all around resets: chains of `expected tag n+1 | DUT tag n`, ending with `queue is empty`. Following **one** reset event from start to end showed that the DUT outputs were on time and correctly tagged; the cascade came from a **single extra output** right after reset, which consumed an expectation in the in-order scoreboard.

Two hypotheses were separated with a directed test: "reset drives `out_valid` wrongly" predicts a phantom after every reset, "a valid stage is not cleared by reset" predicts a phantom only when the pipeline was full. With a full pipeline: phantom. After 5 idle cycles: no errors. Together with `out_valid = X` after power-up (A6), this points to a pipeline valid register missing from the reset branch.

**Lesson:** one wrong event can produce dozens of errors in an in-order checker; group errors by root event before counting bugs.

## Testbench issues found through coverage

After all tests passed, the first coverage report showed `wr_cg` at 64%: the extremes were never hit and zero almost never — impossible with the intended 10% / 5% weights.

1. **`dist` weights on comma-separated items.** The original constraint was written as `-32768, 32767 :/ 10`, `[-128:-1],[1:127] :/ 60` etc. In a `dist`, a weight applies only to the item immediately before it; items without a weight get `:= 1` **per value**. The large negative range alone got 32 639 out of ~32 870 total weight. Fixed by giving every item its own weight.
2. **XSim does not apply `dist` to these variables.** Even with correct weights, printing the randomized values showed a **uniform** distribution over the full 16-bit range — exactly what a `dist` treated as a plain `inside` would give, since the ranges cover the whole domain. The same `dist` written per element without `foreach` crashed the elaborator (`EXCEPTION_ACCESS_VIOLATION`), and moving to unpacked arrays did not help. `dist` on small unsigned scalars (`random_reset`, `delay`) works.
   **Fix:** value class chosen in `pre_randomize()` with `$urandom_range`, constraint by implications (see *Stimulus distribution*). Coverage then reached 100%.

**Lesson:** constrained-random stimulus must be checked, not assumed. No error or warning was produced; only coverage (and printing a few values) revealed that the random test had been generating uniform noise.

## Testbench validation via mutation testing

**Synchronous-reset mutant** (`Design/mutants/vec4_dot_mut_sync_reset.v`): `v3` with `negedge rst_n` removed from the output stage, i.e. a synchronous reset. Running the random test:

- A7–A10 fail at every reset assertion (outputs not cleared 1 ps after `rst_n` falls) — on some resets only A8–A10 fail because `out_valid` happened to be 0 already, showing each output is checked independently;
- A1 fails at the first clock edge inside the reset;
- the scoreboard reports `queue is empty` for the output that was not cleared.

On `v3`, the same test passes with no assertion failing, so the new reset checks have no false alarms and do catch a synchronous reset.

The earlier versions (`vec4_dot.v`, `v1`, `v2`) can be used the same way as natural mutants: each still contains real bugs, and the regression must report FAIL on them.

## Known limitations

- **`cover property` is not supported by XSim** (`XSIM 43-4127`, the statements are ignored). The three cover properties in `vec4_sva.sv` (reset right after a valid input, back-to-back inputs, input in the cycle of reset release) are therefore not measured. The corresponding scenarios are exercised by `vec4_rst_test` and by back-to-back random traffic, and back-to-back traffic is measured by `gap_cg`.
- **"Reset while the pipeline holds transactions" is not a coverpoint.** It is exercised deliberately by `vec4_rst_test` and visible through the scoreboard's `flushed` counter in the random test, but not measured by a covergroup.
- **Reset release is always 1 ns after a clock edge.** Only the assertion of the reset is randomized within the cycle.

## Project structure

| Folder/File | Description |
|---|---|
| `spec.md` | Specification of the DUT (the only reference used during the hunt) |
| `Design/vec4_dot.v` | Original RTL, 3 hidden bugs |
| `Design/vec4_dot_v1.v` / `_v2.v` / `_v3.v` | Fixed versions after each bug report (`v3` = all fixed) |
| `Design/mutants/vec4_dot_mut_sync_reset.v` | `v3` with a synchronous output stage, for mutation testing |
| `reports/BUG-00x_*.md` | Bug reports: symptom, isolation steps, rule, hypothesis, reproduction |
| `Testbench/vec4_pkg.sv` | Package including all UVM class files, in dependency order |
| `Testbench/vec4_inf.sv` | Interface: signals, `drv_cb` / `mon_cb`, `DRIVER` / `MONITOR` modports |
| `Testbench/vec4_wr_itm.sv` / `vec4_rd_itm.sv` | Input and output transactions; class-based value distribution |
| `Testbench/vec4_sequencer.sv` | Sequencer |
| `Testbench/vec4_sequence.sv` | Constrained-random sequence (1000 transactions) |
| `Testbench/vec4_sat_sequence.sv` / `vec4_neg_sequence.sv` / `vec4_satflag_sequence.sv` / `vec4_rst_sequence.sv` | Directed sequences |
| `Testbench/vec4_drv.sv` | Driver: idle cycles, delays, asynchronous reset at a random offset |
| `Testbench/vec4_wr_mon.sv` / `vec4_rd_mon.sv` | Input monitor (also publishes reset events) and output monitor |
| `Testbench/vec4_wr_agn.sv` / `vec4_rd_agn.sv` | Active input agent, passive output agent |
| `Testbench/vec4_ref_model.sv` | Reference model: exact sum, rounding, saturation |
| `Testbench/vec4_scoreboard.sv` | In-order scoreboard with reset flush and end-of-test checks |
| `Testbench/vec4_wr_cov.sv` / `vec4_rd_cov.sv` | Functional coverage |
| `Testbench/vec4_env.sv` | Environment |
| `Testbench/vec4_test.sv` | Random test (base class of all tests) |
| `Testbench/vec4_sat_test.sv` / `vec4_neg_test.sv` / `vec4_satflag_test.sv` / `vec4_rst_test.sv` | Directed tests (factory override of the sequence) |
| `Testbench/vec4_sva.sv` | Assertions, attached via `bind` |
| `Testbench/vec4_top.sv` | Clock, interface, DUT instance, `run_test()` |
| `script/script.py` | Regression script |

## How to run

1. Create a Vivado project.
2. Add **one** DUT version as design source — normally `Design/vec4_dot_v3.v`. All versions define the same module `vec4_dot`, so only one may be enabled at a time.
3. Add **only** these as simulation sources: `Testbench/vec4_inf.sv`, `Testbench/vec4_sva.sv`, `Testbench/vec4_pkg.sv`, `Testbench/vec4_top.sv`. The class files are pulled in through `` `include `` inside `vec4_pkg.sv`; adding them separately compiles them twice.
4. Set the simulation top to `vec4_top`.
5. Select the test:

   ```tcl
   set_property -name {xsim.simulate.xsim.more_options} \
                -value {-testplusarg UVM_TESTNAME=vec4_test} \
                -objects [get_filesets sim_1]
   ```

   Replace `vec4_test` with any test from the table above.
6. Run behavioral simulation, then `run -all` in the Tcl console.

> After changing a file that is only `` `include ``d (any class file), use **Reset Behavioral Simulation** before running again: the incremental compile does not always notice changes in included files.

## Regression script

`script/script.py` runs the whole regression from the command line, without the Vivado GUI. It is an extended version of the [AXI4-Lite regression script](https://github.com/DanielCazacu25/UVM_Based_AXI4_Lite_Testbench); step-by-step instructions for finding the paths and running it are in the [instructions folder](https://github.com/DanielCazacu25/UVM_Based_AXI4_Lite_Testbench/tree/main/instructions) of that repository.

```
cd script
python script.py --number 10 --folder "<path to xsim folder>" --settings "<path to settings64.bat>"
```

The snapshot `vec4_top_behav` must have been compiled once from Vivado with the current sources (see *How to run*).

What is new compared with the AXI4-Lite version:

- **Random vs. directed tests.** `vec4_test` runs with `--number` different seeds; the four directed tests run once, since their values are fixed and another seed changes nothing. `--number 10` therefore means 14 simulations.
- **Assertion failures count.** SVA `$error` messages do not increase the `UVM_ERROR` count, so every line containing `[SVA]` is counted and makes the run FAIL.
- **Scoreboard verdict.** A run passes only if the scoreboard printed `Test PASSED`, in addition to zero warnings, errors, fatals and SVA failures.
- **Merged coverage.** Every run writes its own coverage database (`-cov_db_name <test>_<seed>`). Old databases and the old report are deleted at the start. At the end, **only if every run passed**, one `xcrg` call merges all databases into a single HTML report in `logs/coverage/`. Coverage from a failing run would not prove anything, so no report is generated in that case.

Output in `logs/`: `summary.txt` (one line per run), `errors.txt` (messages of every failing run, including `[SVA]` lines) and `coverage/` (merged HTML report).

## Results

### Regression

![Regression](results/regression.png)

### Merged functional coverage

| Covergroup | Coverage |
|---|---|
| `wr_cg` | 100% |
| `gap_cg` | 100% |
| `rd_cg` | 100% |

![Coverage](results/coverage.png)