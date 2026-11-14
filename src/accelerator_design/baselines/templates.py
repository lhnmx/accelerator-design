"""Trusted template search space shared by all three methods."""
from __future__ import annotations


def legal_lanes(length):
    if length not in (16, 32, 64):
        raise ValueError("Length must be 16, 32 or 64")
    return [x for x in (1, 2, 4, 8, 16, 32, 64) if x <= length]


def render(lanes):
    if type(lanes) is not int or lanes not in (1, 2, 4, 8, 16, 32, 64):
        raise ValueError("Invalid lane count")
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
