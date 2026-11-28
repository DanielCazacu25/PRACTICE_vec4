`include "uvm_macros.svh"
import uvm_pkg::*;

class vec4_rst_sequence extends vec4_sequence;

    `uvm_object_utils(vec4_rst_sequence)

    typedef struct{
        bit signed [15:0] a;
        bit signed [15:0] b;
        bit [1:0] delay;
        bit random_reset;
        shortint before_reset;
    }inputs_pkg;

    shortint i;
    inputs_pkg trns[$];
    int vals[] = '{1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12};

    function void add_trns(bit signed [15:0] a, bit signed [15:0] b, bit [1:0] delay, 
                           bit random_reset, shortint before_reset);
        inputs_pkg res;
        res.a = a;
        res.b = b;
        res.delay = delay;
        res.random_reset = random_reset;
        res.before_reset = before_reset;
        trns.push_back(res);
    endfunction

    function new(string name = "vec4_rst_sequence");

        super.new(name);
        //reset after full pipeline
        for(i = 0;i <= 2; i++) begin
            add_trns(64,vals[i],0,0,0);
        end
        //reset with no waiting for pepiline to become empty
        add_trns(64,vals[9],0,1,0);
        //transactions after reset
        for(i = 3;i <= 5; i++) begin
            add_trns(64,vals[i],0,0,0);
        end
        //reset with waiting for pepiline to become empty
        add_trns(64,vals[10],0,1,5);
        //transactions after reset+waiting
        for(i = 6;i <= 8; i++) begin
            add_trns(64,vals[i],0,0,0);
        end
        
    endfunction

    task body();

        vec4_wr_itm wr_itm;
        
        `uvm_info(get_type_name(),$sformatf("override succeed"),UVM_LOW)

        foreach(trns[k]) begin
            
            wr_itm = vec4_wr_itm :: type_id :: create("wr_itm");

            start_item(wr_itm);
                for(i = 0; i <= 3; i++) begin

                    wr_itm.in_a[i] = trns[k].a;
                    wr_itm.in_b[i] = trns[k].b;
                    

                end
                wr_itm.delay = trns[k].delay;
                wr_itm.random_reset = trns[k].random_reset;
                wr_itm.before_reset = trns[k].before_reset;

            finish_item(wr_itm);
        end
        
    endtask

endclass