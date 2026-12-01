"""Trusted template search space shared by all three methods."""
from __future__ import annotations

import math

LEGAL_TOPOLOGIES = ("ripple", "tree")
LEGAL_PIPELINED = (False, True)
LEGAL_STORAGE_MODES = ("mux", "shift")
LEGAL_ADDER_TYPES = ("behavioral", "carry_save")


def legal_lanes(length):
    if length not in (16, 32, 64):
        raise ValueError("Length must be 16, 32 or 64")
    return [x for x in (1, 2, 4, 8, 16, 32, 64) if x <= length]


def _render_operand_and_product(lanes, storage_mode):
    lines = []
    for g in range(lanes):
        if storage_mode == "shift":
            lines.append(f"    wire signed [7:0] a_elm_{g} = (remaining > {g}) ? a_saved[8*{g} +: 8] : 8'sd0;")
            lines.append(f"    wire signed [7:0] b_elm_{g} = (remaining > {g}) ? b_saved[8*{g} +: 8] : 8'sd0;")
        else:
            lines.append(f"    wire signed [7:0] a_elm_{g} = (index+{g} < N) ? a_saved[8*(index+{g}) +: 8] : 8'sd0;")
            lines.append(f"    wire signed [7:0] b_elm_{g} = (index+{g} < N) ? b_saved[8*(index+{g}) +: 8] : 8'sd0;")
        lines.append(f"    wire signed [15:0] prod_{g} = a_elm_{g} * b_elm_{g};")
        lines.append(f"    wire signed [31:0] ext_{g} = {{{{16{{prod_{g}[15]}}}}, prod_{g}}};")
    return lines


def _render_reduction(lanes, topology, storage_mode, adder_type):
    if storage_mode == "mux" and adder_type == "behavioral" and (lanes == 1 or topology == "ripple"):
        return f"""    wire signed [31:0] sums [0:{lanes}];
    assign sums[0] = 0;
    genvar g;
    generate for (g=0; g<{lanes}; g=g+1) begin: lane
        wire signed [7:0] av = (index+g < N) ? a_saved[8*(index+g) +: 8] : 8'sd0;
        wire signed [7:0] bv = (index+g < N) ? b_saved[8*(index+g) +: 8] : 8'sd0;
        wire signed [15:0] product = av * bv;
        assign sums[g+1] = sums[g] + {{{{16{{product[15]}}}}, product}};
    end endgenerate
    wire signed [31:0] partial = sums[{lanes}];"""

    lines = _render_operand_and_product(lanes, storage_mode)
    if lanes == 1:
        lines.append("    wire signed [31:0] partial = ext_0;")
        return "\n".join(lines)

    if adder_type == "carry_save" and lanes >= 4:
        # 3:2 carry-save reduction tree down to 2 vectors, then a single 32-bit CPA.
        vectors = [f"ext_{g}" for g in range(lanes)]
        csa_idx = 0
        while len(vectors) > 2:
            next_vectors = []
            i = 0
            while i + 2 < len(vectors):
                x, y, z = vectors[i], vectors[i + 1], vectors[i + 2]
                s_name = f"csa_s_{csa_idx}"
                c_name = f"csa_c_{csa_idx}"
                lines.append(f"    wire signed [31:0] {s_name} = {x} ^ {y} ^ {z};")
                lines.append(f"    wire signed [31:0] {c_name} = (({x} & {y}) | ({y} & {z}) | ({x} & {z})) << 1;")
                next_vectors.extend([s_name, c_name])
                csa_idx += 1
                i += 3
            next_vectors.extend(vectors[i:])
            vectors = next_vectors
        lines.append(f"    wire signed [31:0] partial = {vectors[0]} + {vectors[1]};")
        return "\n".join(lines)

    if topology == "ripple":
        lines.append("    wire signed [31:0] sum_0 = ext_0;")
        for g in range(1, lanes):
            lines.append(f"    wire signed [31:0] sum_{g} = sum_{g-1} + ext_{g};")
        lines.append(f"    wire signed [31:0] partial = sum_{lanes-1};")
        return "\n".join(lines)

    # Binary reduction tree
    for g in range(lanes):
        lines.append(f"    wire signed [31:0] tree_0_{g} = ext_{g};")
    stages = int(math.log2(lanes))
    curr_width = lanes
    for s in range(1, stages + 1):
        next_width = curr_width // 2
        for i in range(next_width):
            lines.append(f"    wire signed [31:0] tree_{s}_{i} = tree_{s-1}_{2*i} + tree_{s-1}_{2*i+1};")
        curr_width = next_width
    lines.append(f"    wire signed [31:0] partial = tree_{stages}_0;")
    return "\n".join(lines)


def _render_fsm(lanes, pipelined, storage_mode):
    if storage_mode == "shift":
        state_reg = "    integer remaining;"
        reset_ptr = "remaining <= 0;"
        start_ptr = "remaining <= N;"
        shift_amt = 8 * lanes
        advance_stmt = f"""if (remaining <= {lanes}) begin
                    %DONE_OR_FINAL%
                end else begin
                    a_saved <= a_saved >> {shift_amt};
                    b_saved <= b_saved >> {shift_amt};
                    remaining <= remaining - {lanes};
                end"""
    else:
        state_reg = "    integer index;"
        reset_ptr = "index <= 0;"
        start_ptr = "index <= 0;"
        advance_stmt = f"""if (index + {lanes} >= N) begin
                    %DONE_OR_FINAL%
                end else index <= index + {lanes};"""

    if not pipelined:
        done_block = """result <= accumulator + partial;
                    busy <= 0;
                    done <= 1;"""
        body = advance_stmt.replace("%DONE_OR_FINAL%", done_block)
        fsm = f"""    always @(posedge clk) begin
        if (reset) begin
            busy <= 0; done <= 0; result <= 0;
            a_saved <= 0; b_saved <= 0; {reset_ptr} accumulator <= 0;
        end else begin
            done <= 0;
            if (busy) begin
                accumulator <= accumulator + partial;
                {body}
            end else if (start) begin
                a_saved <= a; b_saved <= b; {start_ptr}
                accumulator <= 0; busy <= 1;
            end
        end
    end"""
    else:
        pipe_advance = advance_stmt.replace("%DONE_OR_FINAL%", "final_chunk <= 1;")
        fsm = f"""    reg signed [31:0] partial_q;
    reg pipe_valid;
    reg final_chunk;

    always @(posedge clk) begin
        if (reset) begin
            busy <= 0; done <= 0; result <= 0;
            a_saved <= 0; b_saved <= 0; {reset_ptr} accumulator <= 0;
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
                    {pipe_advance}
                end
            end else if (start) begin
                a_saved <= a; b_saved <= b; {start_ptr}
                accumulator <= 0; busy <= 1;
                pipe_valid <= 0; final_chunk <= 0;
            end
        end
    end"""
    return state_reg, fsm


def render(lanes, topology="ripple", pipelined=False, storage_mode="mux", adder_type="behavioral"):
    if type(lanes) is not int or lanes not in (1, 2, 4, 8, 16, 32, 64):
        raise ValueError("Invalid lane count")
    if topology not in LEGAL_TOPOLOGIES:
        raise ValueError("Invalid topology: must be ripple or tree")
    if not isinstance(pipelined, bool):
        raise ValueError("Pipelined must be a boolean")
    if storage_mode not in LEGAL_STORAGE_MODES:
        raise ValueError("Invalid storage_mode: must be mux or shift")
    if adder_type not in LEGAL_ADDER_TYPES:
        raise ValueError("Invalid adder_type: must be behavioral or carry_save")

    # Retain exact legacy string for default baseline to preserve hashes
    if topology == "ripple" and not pipelined and storage_mode == "mux" and adder_type == "behavioral":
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

    partial_logic = _render_reduction(lanes, topology, storage_mode, adder_type)
    state_reg, fsm_logic = _render_fsm(lanes, pipelined, storage_mode)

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
{state_reg}
    reg signed [31:0] accumulator;
{partial_logic}
{fsm_logic}
endmodule
"""


def architecture_space(length):
    """One deterministic, source-deduplicated search space for every method."""
    from itertools import product
    from ..core.records import digest
    options, seen = [], set()
    for lanes, topology, pipelined, storage, adder in product(
            legal_lanes(length), LEGAL_TOPOLOGIES, LEGAL_PIPELINED,
            LEGAL_STORAGE_MODES, LEGAL_ADDER_TYPES):
        proposal = dict(lanes=lanes, topology=topology, pipelined=pipelined,
                        storage_mode=storage, adder_type=adder)
        identity = digest(render(**proposal))
        if identity not in seen:
            seen.add(identity)
            options.append(proposal)
    return options
