`timescale 1ns/1ps
module tb_dot_product;
    parameter integer N = 16;
    reg clk = 0;
    reg reset = 0;
    reg start = 0;
    reg [8*N-1:0] a = 0, b = 0;
    wire busy, done;
    wire signed [31:0] result;
    integer expected, ai, bi, i, trial;
    integer seed = 2026;
    integer checks = 0;
    dot_product #(.N(N)) dut (.*);
    always #5 clk = ~clk;

    task tick;
        begin
            @(posedge clk);
            #1; // Read after nonblocking sequential assignments settle.
        end
    endtask

    task reset_device;
        begin
            reset = 1;
            tick;
            if (busy !== 0 || done !== 0 || result !== 0)
                $fatal(1, "Reset did not clear outputs");
            reset = 0;
            start = 0;
        end
    endtask

    // Keep start high during computation and alter external inputs.
    // Neither may disturb the captured transaction or accept a new one
    // on its completion edge.
    task run_case(input integer answer);
        integer cycle;
        begin
            start = 1;
            tick;
            if (busy !== 1 || done !== 0)
                $fatal(1, "Start was not accepted");
            a = 0;
            b = 0;
            for (cycle = 1; cycle <= N; cycle = cycle + 1) begin
                tick;
                if (cycle < N && (busy !== 1 || done !== 0))
                    $fatal(1, "Incorrect handshake at cycle %0d", cycle);
            end
            if (done !== 1 || busy !== 0 || result !== answer)
                $fatal(1, "Expected %0d at cycle %0d, got %0d (done=%b busy=%b)",
                       answer, N, result, done, busy);
            start = 0;
            tick;
            if (done !== 0 || busy !== 0 || result !== answer)
                $fatal(1, "Done pulse, busy-start rejection or result stability failed");
            repeat (2) tick;
            if (result !== answer || busy !== 0 || done !== 0)
                $fatal(1, "Idle output stability failed");
            checks = checks + 1;
        end
    endtask

    initial begin
        $dumpfile("waveform.vcd");
        $dumpvars(0, tb_dot_product);
        reset_device;
        // Visual demo: (1*2) + (2*2) + ... + (N*2) = N*(N+1).
        for (i = 0; i < N; i = i + 1) begin
            a[8*i +: 8] = i + 1;
            b[8*i +: 8] = 2;
        end
        run_case(N * (N + 1));
        $display("DEMO PASS: N=%0d result=%0d latency=%0d cycles", N, result, N);
        $dumpoff; // Keep the visual example short; remaining checks still run.

        // Zero, positive/negative extremes, cancellation, then seeded random.
        for (trial = 0; trial < 105; trial = trial + 1) begin
            expected = 0;
            for (i = 0; i < N; i = i + 1) begin
                case (trial)
                    0: begin ai = 0; bi = 0; end
                    1: begin ai = -128; bi = -128; end
                    2: begin ai = -128; bi = 127; end
                    3: begin ai = 127; bi = 127; end
                    4: begin ai = (i % 2 == 0) ? 127 : -127; bi = 127; end
                    default: begin
                        ai = ($random(seed) & 255) - 128;
                        bi = ($random(seed) & 255) - 128;
                    end
                endcase
                a[8*i +: 8] = ai;
                b[8*i +: 8] = bi;
                expected = expected + ai * bi;
            end
            run_case(expected);
        end

        // Reset cancels in-flight work and takes precedence over start.
        a = {N{8'd3}};
        b = {N{8'd4}};
        start = 1;
        tick;
        tick;
        reset_device;
        repeat (N+2) begin
            tick;
            if (busy !== 0 || done !== 0 || result !== 0)
                $fatal(1, "Stale completion after reset");
        end
        a = {N{8'd3}};
        b = {N{8'd4}};
        run_case(12*N);

        // A continuously asserted start can accept at L+1, not at L.
        a = {N{8'd1}};
        b = {N{8'd1}};
        start = 1;
        tick;
        repeat (N) tick;
        if (done !== 1 || busy !== 0 || result !== N)
            $fatal(1, "First continuous-start transaction failed");
        a = {N{8'd2}};
        tick;
        if (busy !== 1 || done !== 0)
            $fatal(1, "Next transaction not accepted at L+1");
        start = 0;
        repeat (N) tick;
        if (done !== 1 || busy !== 0 || result !== 2*N)
            $fatal(1, "Second continuous-start transaction failed");
        tick;
        if (done !== 0) $fatal(1, "Done lasted longer than one cycle");
        $display("PASS: N=%0d, %0d arithmetic cases plus reset and continuous-start checks", N, checks);
        $finish;
    end

    initial begin
        #1000000;
        $fatal(1, "Simulation timeout");
    end
endmodule
