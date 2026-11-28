`include "uvm_macros.svh"
import uvm_pkg::*;

typedef logic signed [15:0] in_type;

class vec4_wr_itm extends uvm_sequence_item;

    rand in_type  in_a[4];
    rand in_type  in_b[4];
    rand logic [1:0] delay;
    rand bit random_reset;
    logic [3:0] in_tag;
    bit is_reset;
    int gap;
    shortint before_reset = 0;
    bit [2:0] a_sel[4];
    bit [2:0] b_sel[4];


    `uvm_object_utils(vec4_wr_itm)

    function new(string name = "vec4_wr_itm");

            super.new(name);
            
        endfunction

    function void pre_randomize();
        foreach(a_sel[i]) begin
            a_sel[i] = pick_class();
            b_sel[i] = pick_class();
        end
    endfunction

    function bit [2:0] pick_class();
        int r = $urandom_range(0, 99);
        if (r < 5)  return 0;   // -32768        5%
        if (r < 10) return 1;   // 32767         5%
        if (r < 20) return 2;   // 0            10%
        if (r < 50) return 3;   // [-128:-1]    30%
        if (r < 80) return 4;   // [1:127]      30%
        if (r < 90) return 5;   // mari negative 10%
        return 6;               // mari pozitive 10%
    endfunction

    constraint value_distribution {
        foreach(in_a[i]) {
            (a_sel[i] == 0) -> (in_a[i] == -32768);
            (a_sel[i] == 1) -> (in_a[i] == 32767);
            (a_sel[i] == 2) -> (in_a[i] == 0);
            (a_sel[i] == 3) -> (in_a[i] inside {[-128:-1]});
            (a_sel[i] == 4) -> (in_a[i] inside {[1:127]});
            (a_sel[i] == 5) -> (in_a[i] inside {[-32767:-129]});
            (a_sel[i] == 6) -> (in_a[i] inside {[128:32766]});
        }
        foreach(in_b[i]) {
            (b_sel[i] == 0) -> (in_b[i] == -32768);
            (b_sel[i] == 1) -> (in_b[i] == 32767);
            (b_sel[i] == 2) -> (in_b[i] == 0);
            (b_sel[i] == 3) -> (in_b[i] inside {[-128:-1]});
            (b_sel[i] == 4) -> (in_b[i] inside {[1:127]});
            (b_sel[i] == 5) -> (in_b[i] inside {[-32767:-129]});
            (b_sel[i] == 6) -> (in_b[i] inside {[128:32766]});
        }
    }
    constraint rare_reset {
        random_reset dist {1 := 5, 0 := 95};
    }
    constraint common_back_to_back {
        delay dist {0 := 65, [1:3] :/ 35};
    }
endclass