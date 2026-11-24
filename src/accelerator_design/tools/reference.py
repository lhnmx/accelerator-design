"""Golden integer arithmetic and declarative test generation."""
from __future__ import annotations

import random


def validate_cases(cases, length, maximum=32):
    if not isinstance(cases, list) or len(cases) > maximum:
        raise ValueError("Supplemental cases must be a bounded list")
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"a", "b"}:
            raise ValueError("A case contains only a and b input vectors")
        for values in case.values():
            if not isinstance(values, list) or len(values) != length:
                raise ValueError("Wrong vector length")
            if any(type(x) is not int or not -128 <= x <= 127 for x in values):
                raise ValueError("Inputs must be signed 8-bit integers")
    return cases


def dot(a, b):
    if len(a) != len(b):
        raise ValueError("Vector lengths differ")
    validate_cases([{"a": a, "b": b}], len(a))
    return sum(x * y for x, y in zip(a, b))


def suite(length, seed, count):
    rng = random.Random(seed)
    cases = [
        {"a": [0]*length, "b": [0]*length},
        {"a": [-128]*length, "b": [-128]*length},
        {"a": [-128]*length, "b": [127]*length},
        {"a": [127]*length, "b": [127]*length},
        {"a": [127 if i % 2 else -127 for i in range(length)], "b": [127]*length},
        {"a": list(range(1, length+1)), "b": [2]*length},
    ]
    for _ in range(count):
        cases.append({k: [rng.randint(-128, 127) for _ in range(length)] for k in ("a", "b")})
    return cases


def packed(values):
    return sum((x & 255) << (8*i) for i, x in enumerate(values))


def testbench(length, cases, cycle_limit):
    """All expected answers and timing checks originate in trusted Python."""
    calls = []
    for case in cases:
        answer = dot(case["a"], case["b"])
        literal = ("-" if answer < 0 else "") + "32'sd" + str(abs(answer))
        calls.append(f"run_case({8*length}'h{packed(case['a']):x}, "
                     f"{8*length}'h{packed(case['b']):x}, {literal});")
    return """`timescale 1ns/1ps
module tb;
    localparam integer N = %d;
    localparam integer LIMIT = %d;
    reg clk=0, reset=0, start=0;
    reg [8*N-1:0] a=0, b=0;
    wire busy, done;
    wire signed [31:0] result;
    integer latency=0, cycles=0, checks=0, offset, k;
    dot_product #(.N(N)) dut(.*);
    always #5 clk=~clk;
    task tick;
        begin @(posedge clk); #1; end
    endtask
    task wait_complete(input integer answer);
        begin
            cycles=0;
            while (cycles < LIMIT && done !== 1'b1) begin
                tick; cycles=cycles+1;
                if (done !== 1'b0 && done !== 1'b1) $fatal(1, "Unknown done");
                if (done === 1'b0 && busy !== 1'b1) $fatal(1, "Busy dropped early");
            end
            if (done !== 1'b1 || busy !== 1'b0 || result !== answer)
                $fatal(1, "Timeout/arithmetic/handshake: case=%%0d expected=%%0d actual=%%0d cycles=%%0d",
                       checks, answer, result, cycles);
            if (cycles < 1) $fatal(1, "Latency must be positive");
            if (latency == 0) latency=cycles;
            if (cycles != latency) $fatal(1, "Input-dependent latency");
        end
    endtask
    task accept(input [8*N-1:0] av, bv);
        begin
            a=av; b=bv; start=1;
            tick;
            if (busy !== 1'b1 || done !== 1'b0) $fatal(1, "Start not accepted");
            // Keep start high to test every busy edge including completion.
            a=0; b=0;
        end
    endtask
    task run_case(input [8*N-1:0] av, bv, input integer answer);
        begin
            accept(av,bv);
            wait_complete(answer);
            start=0;
            repeat (3) begin
                tick;
                if (done !== 1'b0 || busy !== 1'b0 || result !== answer)
                    $fatal(1, "Done pulse or idle result stability");
            end
            checks=checks+1;
        end
    endtask
    initial begin
        reset=1; start=1; tick;
        if (busy !== 0 || done !== 0 || result !== 0) $fatal(1, "Reset priority");
        reset=0; start=0;
        %s
        // Continuous start: accept the next transaction at L+1, not L.
        accept({N{8'd1}}, {N{8'd1}});
        wait_complete(N);
        accept({N{8'd2}}, {N{8'd3}});
        wait_complete(6*N);
        start=0; tick;
        if (done !== 0 || busy !== 0 || result !== 6*N) $fatal(1, "Back-to-back stability");
        // Reset early and at the would-be completion edge.
        for (k=0; k<2; k=k+1) begin
            accept({N{8'd3}}, {N{8'd4}});
            offset=(k==0) ? 0 : latency-1;
            repeat (offset) tick;
            reset=1; tick;
            if (busy !== 0 || done !== 0 || result !== 0) $fatal(1, "Reset cancellation");
            reset=0; start=0;
            repeat (LIMIT+2) begin
                tick;
                if (busy !== 0 || done !== 0 || result !== 0) $fatal(1, "Stale completion");
            end
            run_case({N{8'd3}}, {N{8'd4}}, 12*N);
        end
        $display("EVAL_PASS latency=%%0d interval=%%0d cases=%%0d", latency, latency+1, checks);
        $finish;
    end
    initial begin
        #%d; $fatal(1, "Harness watchdog");
    end
endmodule
""" % (length, cycle_limit, "\n        ".join(calls),
       (len(cases)+20)*(cycle_limit+10)*20)


testbench.__test__ = False

