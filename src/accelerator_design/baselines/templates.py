"""Trusted template search space shared by all three methods."""
from __future__ import annotations

import math

LEGAL_TOPOLOGIES = ("ripple", "tree")
LEGAL_PIPELINED = (False, True)


def legal_lanes(length):
    if length not in (16, 32, 64):
        raise ValueError("Length must be 16, 32 or 64")
    return [x for x in (1, 2, 4, 8, 16, 32, 64) if x <= length]


def render(lanes, topology="ripple", pipelined=False):
    if type(lanes) is not int or lanes not in (1, 2, 4, 8, 16, 32, 64):
        raise ValueError("Invalid lane count")
    if topology not in LEGAL_TOPOLOGIES:
        raise ValueError("Invalid topology: must be ripple or tree")
    if not isinstance(pipelined, bool):
        raise ValueError("Pipelined must be a boolean")

    # Retain exact legacy string for default baseline to preserve hashes
    if topology == "ripple" and not pipelined:
        return """`timescale 1ns/1ps
// Trusted integer dot-product template; one operation in flight.
module dot_product #(parameter integer N = 16) (
    input wire clk, reset, start,
    input wire [8*N-1:0] a, b,
    output reg busy, done,
    output reg signed [31:0] result
);
    localparam integer LANES = %d;
    reg [8*N-1:0] a_saved, b_saved;
    integer index;
    reg signed [31:0] accumulator;
    wire signed [31:0] sums [0:LANES];
    assign sums[0] = 0;
    genvar g;
    generate for (g=0; g<LANES; g=g+1) begin: lane
        wire signed [7:0] av = (index+g < N) ? a_saved[8*(index+g) +: 8] : 8'sd0;
        wire signed [7:0] bv = (index+g < N) ? b_saved[8*(index+g) +: 8] : 8'sd0;
        wire signed [15:0] product = av * bv;
        assign sums[g+1] = sums[g] + {{16{product[15]}}, product};
    end endgenerate
    wire signed [31:0] partial = sums[LANES];
    always @(posedge clk) begin
        if (reset) begin
            busy <= 0; done <= 0; result <= 0;
            a_saved <= 0; b_saved <= 0; index <= 0; accumulator <= 0;
        end else begin
            done <= 0;
            if (busy) begin
                accumulator <= accumulator + partial;
                if (index + LANES >= N) begin
                    result <= accumulator + partial;
                    busy <= 0;
                    done <= 1;
                end else index <= index + LANES;
            end else if (start) begin
                a_saved <= a; b_saved <= b; index <= 0;
                accumulator <= 0; busy <= 1;
            end
        end
    end
endmodule
""" % lanes

    # Extended options: binary tree reduction and/or 1-stage pipelining
    if lanes == 1 or topology == "ripple":
        partial_logic = f"""    wire signed [31:0] sums [0:{lanes}];
    assign sums[0] = 0;
    genvar g;
    generate for (g=0; g<{lanes}; g=g+1) begin: lane
        wire signed [7:0] av = (index+g < N) ? a_saved[8*(index+g) +: 8] : 8'sd0;
        wire signed [7:0] bv = (index+g < N) ? b_saved[8*(index+g) +: 8] : 8'sd0;
        wire signed [15:0] product = av * bv;
        assign sums[g+1] = sums[g] + {{{{16{{product[15]}}}}, product}};
    end endgenerate
    wire signed [31:0] partial = sums[{lanes}];"""
    else:
        # Binary reduction tree
        lines = []
        for g in range(lanes):
            lines.append(f"    wire signed [7:0] a_elm_{g} = (index+{g} < N) ? a_saved[8*(index+{g}) +: 8] : 8'sd0;")
            lines.append(f"    wire signed [7:0] b_elm_{g} = (index+{g} < N) ? b_saved[8*(index+{g}) +: 8] : 8'sd0;")
            lines.append(f"    wire signed [15:0] prod_{g} = a_elm_{g} * b_elm_{g};")
            lines.append(f"    wire signed [31:0] tree_0_{g} = {{{{16{{prod_{g}[15]}}}}, prod_{g}}};")

        stages = int(math.log2(lanes))
        curr_width = lanes
        for s in range(1, stages + 1):
            next_width = curr_width // 2
            for i in range(next_width):
                lines.append(f"    wire signed [31:0] tree_{s}_{i} = tree_{s-1}_{2*i} + tree_{s-1}_{2*i+1};")
            curr_width = next_width
        lines.append(f"    wire signed [31:0] partial = tree_{stages}_0;")
        partial_logic = "\n".join(lines)

    if not pipelined:
        fsm_logic = f"""    always @(posedge clk) begin
        if (reset) begin
            busy <= 0; done <= 0; result <= 0;
            a_saved <= 0; b_saved <= 0; index <= 0; accumulator <= 0;
        end else begin
            done <= 0;
            if (busy) begin
                accumulator <= accumulator + partial;
                if (index + {lanes} >= N) begin
                    result <= accumulator + partial;
                    busy <= 0;
                    done <= 1;
                end else index <= index + {lanes};
            end else if (start) begin
                a_saved <= a; b_saved <= b; index <= 0;
                accumulator <= 0; busy <= 1;
            end
        end
    end"""
    else:
        fsm_logic = f"""    reg signed [31:0] partial_q;
    reg pipe_valid;
    reg final_chunk;

    always @(posedge clk) begin
        if (reset) begin
            busy <= 0; done <= 0; result <= 0;
            a_saved <= 0; b_saved <= 0; index <= 0; accumulator <= 0;
            partial_q <= 0; pipe_valid <= 0; final_chunk <= 0;
        end else begin
            done <= 0;
            if (busy) begin
                if (pipe_valid) begin
                    accumulator <= accumulator + partial_q;
                    if (final_chunk) begin
                        result <= accumulator + partial_q;
                        busy <= 0;
                        done <= 1;
                        pipe_valid <= 0;
                        final_chunk <= 0;
                    end
                end
                if (!final_chunk) begin
                    partial_q <= partial;
                    pipe_valid <= 1;
                    if (index + {lanes} >= N) begin
                        final_chunk <= 1;
                    end else begin
                        index <= index + {lanes};
                    end
                end
            end else if (start) begin
                a_saved <= a; b_saved <= b; index <= 0;
                accumulator <= 0; busy <= 1;
                pipe_valid <= 0; final_chunk <= 0;
            end
        end
    end"""

    return f"""`timescale 1ns/1ps
// Trusted integer dot-product template; one operation in flight.
module dot_product #(parameter integer N = 16) (
    input wire clk, reset, start,
    input wire [8*N-1:0] a, b,
    output reg busy, done,
    output reg signed [31:0] result
);
    localparam integer LANES = {lanes};
    reg [8*N-1:0] a_saved, b_saved;
    integer index;
    reg signed [31:0] accumulator;
{partial_logic}
{fsm_logic}
endmodule
"""
