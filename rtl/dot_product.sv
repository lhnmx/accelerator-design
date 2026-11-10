`timescale 1ns/1ps
// Sequential baseline: one signed multiply-accumulate per cycle.
// Element i is in bits [8*i +: 8]. Inputs are captured on start.
module dot_product #(
    parameter integer N = 16
) (
    input wire clk,
    input wire reset,
    input wire start,
    input wire [8*N-1:0] a,
    input wire [8*N-1:0] b,
    output reg busy,
    output reg done,
    output reg signed [31:0] result
);
    reg [8*N-1:0] a_saved, b_saved;
    integer index;
    reg signed [31:0] accumulator;
    wire signed [7:0] a_element = a_saved[8*index +: 8];
    wire signed [7:0] b_element = b_saved[8*index +: 8];
    wire signed [15:0] product = a_element * b_element;
    wire signed [31:0] extended_product = {{16{product[15]}}, product};
    wire signed [31:0] next_sum = accumulator + extended_product;

    always @(posedge clk) begin
        if (reset) begin
            busy <= 0;
            done <= 0;
            result <= 0;
            index <= 0;
            accumulator <= 0;
            a_saved <= 0;
            b_saved <= 0;
        end else begin
            done <= 0;
            if (busy) begin
                accumulator <= next_sum;
                if (index == N-1) begin
                    result <= next_sum;
                    busy <= 0;
                    done <= 1;
                end else begin
                    index <= index + 1;
                end
            end else if (start) begin
                a_saved <= a;
                b_saved <= b;
                accumulator <= 0;
                index <= 0;
                busy <= 1;
            end
        end
    end
endmodule
