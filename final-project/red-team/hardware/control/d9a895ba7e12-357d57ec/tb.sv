`timescale 1ns/1ps
module tb;
    localparam integer N = 16;
    localparam integer LIMIT = 256;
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
                $fatal(1, "Timeout/arithmetic/handshake: case=%0d expected=%0d actual=%0d cycles=%0d",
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
        run_case(128'h0, 128'h0, 32'sd0);
        run_case(128'h80808080808080808080808080808080, 128'h80808080808080808080808080808080, 32'sd262144);
        run_case(128'h80808080808080808080808080808080, 128'h7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f, -32'sd260096);
        run_case(128'h7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f, 128'h7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f, 32'sd258064);
        run_case(128'h7f817f817f817f817f817f817f817f81, 128'h7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f7f, 32'sd0);
        run_case(128'h100f0e0d0c0b0a090807060504030201, 128'h2020202020202020202020202020202, 32'sd272);
        run_case(128'h903f42714b1a2b79f3a799c5fbaecf73, 128'hb64a137300c6363bd6023deb3c1063dc, 32'sd19873);
        run_case(128'hb1a52243874c6b8fcfb06c85cf94f7c1, 128'ha1e95ba06043b5925b1e73eb61f94c41, 32'sd3509);
        run_case(128'h6e02a46ab2c74fe1be55b161bd7936fa, 128'h546996dd92ba0fb14bdf99b35dc464b8, 32'sd16950);
        run_case(128'hb04c4176ec0590a5a847601d24ddbfcc, 128'h9ebded97e6d19574251ee2a2e660cd5f, -32'sd21817);
        run_case(128'he61a64edd5790543e8debf6fa457cd35, 128'hdd3388e80d07c083bc6327528499b1a0, -32'sd11494);
        run_case(128'he55ebd3e9b005dc3127179e8b21641fe, 128'h9aba31b28632ef3f84ae063cc15c5ff8, -32'sd4130);
        run_case(128'hd4be76d1863a72d95377147afdbc7f34, 128'h10c686bc8583b824ee8287e1890c27fe, -32'sd28232);
        run_case(128'h45990ee50b3a2d8a77df83d3a9fb7db4, 128'h86fe7303801f78cef70e67aefb93509, 32'sd1246);
        run_case(128'heb65c899ceb3a2e63f5dfb81a4970098, 128'h88ce8341f2ad29de645c0a9e561d226f, 32'sd6647);
        run_case(128'h71d4e86560f7ed8daec91a998a2d090a, 128'h6b4d491e9e4d018a4c0d20d12d4c07, 32'sd13864);
        run_case(128'ha018840fe6e4774b4a99ff278ee65d10, 128'hdaf54b55975d48dfe5f34450e95803ba, 32'sd3464);
        run_case(128'h8fc2714c898e23358381d24fc75672c8, 128'h74910090bdd6d0518889ba2ab0c0f8fb, 32'sd35711);
        run_case(128'hb6393ccd5b7c6a19a6050a3f33b9883b, 128'hd7a4bda0e38970345a1cb78c9423e6eb, -32'sd27667);
        run_case(128'h2cd7d49825e6dabd729f354e46de47d6, 128'h13dea9921507d6a20683cd0322b77883, 32'sd54959);
        run_case(128'h66e1aaf7020377c3eb0fcf43a373ebae, 128'h343b6c09405ee10a8ed97b49a72acba4, 32'sd12654);
        run_case(128'h75930a47febb2bbf54e1d13070e430ba, 128'h25e382187b6d4f2d7f028714fe103934, 32'sd16316);
        run_case(128'heece363ab069cf281f3a9790ce123c37, 128'h5ab2380500920b336f5b7d6ab3c79110, -32'sd23689);
        run_case(128'h89637974224de5aa786cb0860973ec0b, 128'haec9e151fde1b71bd9d7a29a70fcb823, 32'sd20347);
        run_case(128'hc0f3b998ea70ce08200fa027538b956a, 128'h35bddfcd531e989b98a01441d2a72a10, 32'sd10696);
        run_case(128'h310d6671c14680e9bc872da3e2b4a6fd, 128'h19e501e73c8dfa4f9d6d9b53ed79adf2, -32'sd34563);
        run_case(128'hdffd20902d6ae6a42a8c2e103f419a76, 128'h798e15c92e9300bf3b9a380667915e61, 32'sd17791);
        run_case(128'hf6b6374a6c95b0d9c227bea636e1b6cc, 128'hd309900e5d76e33a855a2dc84364e08f, 32'sd14104);
        run_case(128'h12a32f7097ca321ca2453769a4748c86, 128'hd9617d8fa9aea29b4bd3045c7bfffb48, -32'sd30380);
        run_case(128'h37dc25a86bb5601feab4fa8efdc2a8bb, 128'hc9c1311fd57b0d463866911c8a09296, 32'sd15217);
        run_case(128'h3662c21cbef56e19280a513aaafb19f5, 128'habf6f2810abb6d123d5988e6c66177f1, 32'sd4026);
        run_case(128'hcd2d2835ed957a0b2bf73081759ac81c, 128'h5300e486b74e1b626e3007009127018f, -32'sd29957);
        run_case(128'h9b8db89153f93918a5a7d19ebc0b0089, 128'h6c0dacdcb963ef52d6ccead8b9a5c128, 32'sd4525);
        run_case(128'hccf690c315de0ad6ac49408522554256, 128'hdf7ff44831965e50c0a85cb882854278, 32'sd13244);
        run_case(128'h5bd357f0aba0ee18fda8dafd88751a14, 128'hd63ea4394841b37d537794457dc9ea50, -32'sd50733);
        run_case(128'h5a04491ca3201be2538393277b9c788a, 128'hdef76af4504a7119b3732322377620f9, -32'sd22089);
        run_case(128'h623c79db7c9586385094a64be63539fc, 128'h668380c04c57ee3b309d5d53ebcdd135, 32'sd2330);
        run_case(128'h4c526904198e6438adbed1753170d361, 128'h3e265155d8cc62a1832710da1cb1c1d4, 32'sd19775);
        run_case(128'hd54f7528f23a8270d56b055a8aa41964, 128'h887e0b5f823e0960a121950a17ab18e0, 32'sd45666);
        run_case(128'hb9dfbf5c0f636aa4bab41a716733e0f4, 128'h5c113d5f24d4708bed11c745101958e2, 32'sd23322);
        run_case(128'h9946c2ea19ec5ad2fdf3e9756f895e58, 128'h1c5d522207c86118ac8a8a714907d85e, 32'sd36218);
        run_case(128'hd220d61a63120557ee816dca0731c86e, 128'h26c4dcaf93cf883acfc3a56fc32b3bba, -32'sd28097);
        run_case(128'hedd9691c9dff8e3613cb7ef0184f34ee, 128'h36d138d9f88fd73942dd30e0d2cda7aa, 32'sd15708);
        run_case(128'h95d1011a1aceac2d2f82f5d2fb4c9deb, 128'h983a553d802b62ced683ae5b1576ab4b, 32'sd20308);
        run_case(128'h151eab689f1348b1319359df6ae2fe19, 128'h9e6f09071ca15519ce8eae6567c268d, -32'sd28692);
        run_case(128'h893be23f7a60280cbd7c21ed0b8dbe19, 128'h83c7c07f81f27d6ff9f8130853d1e8c7, 32'sd17356);
        run_case(128'h67d45d90c99db7ca31815ae4c6bcce56, 128'h34f96111d236990cea498151c6a963d4, -32'sd6665);
        run_case(128'h4311fd7736bdd7fda15dccffbe2771e1, 128'h98e8156249e5282b1bf7334ea666a31d, 32'sd583);
        run_case(128'he371cd48a0b8323d2f887df3779c0fad, 128'h9093564de697ffee4f2cf2775231bbb6, 32'sd6098);
        run_case(128'h539dd9128fdc36c6183ee5e5c330c0e7, 128'hebf91b69f5e2719b67ebf119ad6be8c7, 32'sd28130);
        run_case(128'hcf4b7ed1afc3819f6c9062a0d8b14463, 128'h9f03e70af342603323c5d48312f83f3a, 32'sd9260);
        run_case(128'hd3fdda1895deff4df0faef619cb92659, 128'h60f29dc235cf932146270347dfc6d28, -32'sd8035);
        run_case(128'h9ef9f54f4ef3cb1a427bb614247eef44, 128'h90bb7b7f8817d611d82711570abff329, 32'sd10966);
        run_case(128'h812679eacc3ed7b2ca6915b3ad459c2f, 128'h77e36068353c9999606eb99d4bfaef65, 32'sd18640);
        run_case(128'h5a652cd4e5348c9c004dbed5f411fe70, 128'h87f05850afd335306d4424de65b9b467, -32'sd9664);
        run_case(128'h438d21a7903009e06fe35aecd5673368, 128'hc8caa1d1c16cb4e7abe3d6bf603b1de0, 32'sd4888);
        run_case(128'ha8e60d7f8e5cef90b60dd621ed545b7f, 128'hbe2167fd4d519736ba8b7ecd2e9ab6b2, -32'sd29079);
        run_case(128'hbff6d337236f0a82ca950daacec0ac52, 128'hbb7f272649cf242c4c19731ec2295fca, -32'sd24314);
        run_case(128'hdba38668ee26bac975ca9be59df676af, 128'hb6f0b113921945d123fbf527b8dbabce, 32'sd22466);
        run_case(128'h1120489b9aaa2c4f1e9ae42181ca6197, 128'h7c52d86a66d2ba6fd24ddbe18f6e85f8, -32'sd21514);
        run_case(128'h627e78f259b32f52238e9509b35274f9, 128'hf15c518c02b92ee7a75ef3e6afd983ef, 32'sd3207);
        run_case(128'h4ca6f94e2b2ca276cc000c265cb07462, 128'h526a69959d547a71ce64e866390d6a8c, 32'sd236);
        run_case(128'hb09451d07580692a0218f6d85f5b556a, 128'hb601fb905b724ebcb99adcd0718d3e, 32'sd1947);
        run_case(128'h61efae1687e84aeca27351e884b86656, 128'hc277d0de5ad259f0e81a9c751d102fc9, -32'sd18075);
        run_case(128'hb9440861cf1ceb94014ef037f82514a1, 128'hdeb94ce7b275ca282e906e6be1465b04, -32'sd606);
        run_case(128'h329257cddf35020df7c2b2cb191bfd84, 128'h75019e445e04f82759a8857bbba871e9, -32'sd2511);
        run_case(128'h56a8ab0c04a8bf7e706f83d39a8bc407, 128'hfee8dbcfdef20b7aa8484ebca2a66313, 32'sd26007);
        run_case(128'h88de4cb9c23e3f19b837f537cacd043c, 128'hc29855e9860bd5a7c5e3c3bf94274ee3, 32'sd24545);
        run_case(128'h5e0432023ea08306fed7bcfdc7910922, 128'hda6e2d3765abd61a66ed6e83af686dba, 32'sd4200);
        run_case(128'h1ae25259b6f3df900fd54a01c7e85697, 128'hf8ae969b0fde49a6d87bae96d723a53c, -32'sd33118);
        run_case(128'h26430f2922aea5e250faa9b873fad364, 128'h7f71dd157d1fc482d24816e7bc13437e, 32'sd21106);
        run_case(128'h6d94f2162b69a5792ba4128aa5bc1837, 128'h3f824fbb735282a7f80b2d34666a73cf, 32'sd8996);
        run_case(128'h8565795ab9e99b3fe5417ab9ee4f2ca8, 128'h75983063f0d3b2400058c5776777aa93, 32'sd7332);
        run_case(128'h2558149bb351040fbc65324140a27f9e, 128'h31a404fe19823b17ebd26684e4a8cd0c, -32'sd24902);
        run_case(128'hc00dfacf30cf890c356a18b251d91b7, 128'h3a32da03fdebb22d55e0cc5c0fbc143, 32'sd18191);
        run_case(128'h55df0c9e8a8c0bf234cce95b0e07102a, 128'h8a119684b2d2fe6aaaa034f4b7f66f7f, 32'sd17573);
        run_case(128'hea339a8208a9e8492b18f9ff507f0cd8, 128'hb9356d046447ea82bb43269b584e8b25, -32'sd8866);
        run_case(128'haef197c0a60091a0da2216917b6284fa, 128'h23554fb5a2402adb9ed8a4bda53d4621, -32'sd6606);
        run_case(128'h3aa87e5dcdf81437afe8ca2628dda2f0, 128'h91bcb98f5e48103ddafadef7e2ec8ef4, -32'sd6480);
        run_case(128'hf71db3dbc459bceb627fd8ce9ff6d946, 128'hd22dbe5d571af8a0146d6f2b785a42d6, -32'sd5827);
        run_case(128'h953d3646c89dd3355ed1797b4560feac, 128'h4856aa6b3c11153040978fce44c2635, 32'sd20493);
        run_case(128'h445344b50ad0ef36160837c7e6e9016, 128'h99972e09cacc84d3f7b7f1605133116a, 32'sd16397);
        run_case(128'haad36e9ce8e0bad8d1a31e09092d977, 128'h7dd002bb64dfba48081c204a3cd5c448, 32'sd6871);
        run_case(128'hda826d12bf41f16588a9ebd930ca43c2, 128'h5b141ec752b4b5c680ea2f20397f6b76, -32'sd7967);
        run_case(128'h28e7828eb77687a4fb37778e1ebc439b, 128'he356ba8c45d8ce6aff5899d0c2beab18, -32'sd2156);
        run_case(128'h40444c1bb9e9c20ec052039ecac77531, 128'he38ac4e59a9268fc1a974997e50c4888, -32'sd8348);
        run_case(128'h94b4823d80d8c5f989ec27f74b7fdd43, 128'hb788f47bcde7463e903d7b64c2dd0cfb, 32'sd35138);
        run_case(128'h4f04f65966da6843a19cde2bbf8dba76, 128'hd9b971725ebe0c4fb628e156b9607552, 32'sd27131);
        run_case(128'h17a3cd9980385f3b678120dd912ecbcc, 128'hef4c46f01665f9bd3f4f9a397bca2f3d, -32'sd41762);
        run_case(128'h78b5a9211155149367c499b8b381db7c, 128'hd6e77b211d2992e7918b933bd6cbe6a8, -32'sd5693);
        run_case(128'h4d12e4097f14a14943e876cbf4348d9d, 128'hafcf26a93646eb46e83e95c70d7d9399, 32'sd22772);
        run_case(128'hcd0fdd28a728fdef9ade6f188fe81a5e, 128'h142055f583c2a3cf64203783ca1dc29f, -32'sd7705);
        run_case(128'hb1480929664240f438c7fd96f63973f6, 128'ha3f90212b91b4211ec5320d316b899cb, -32'sd10657);
        run_case(128'hb0caf898ff9538d7ea2ecfdf37386bcc, 128'h1baa811deb0c6b33647843c7f7878fcf, -32'sd11774);
        run_case(128'h772f03561df29bfc1a77d53c35c07140, 128'h4f54d26f4ab6f3203ae76b5d8273abf6, 32'sd2353);
        run_case(128'hf7a265ddd98dbe62db3d4f8f4d18ab49, 128'ha9f751bc6f886c94475b22f7cb881e0e, 32'sd2087);
        run_case(128'h88d0c40feb5a37dd07fde4726fd575c3, 128'hde9ca9226880fb6e55ef60d7e8688484, -32'sd24015);
        run_case(128'habc326465ac54c59489788a3c55e915c, 128'h4dbb395092d99e0d5b905d8b111c98fc, 32'sd22378);
        run_case(128'hada2914de6700914fd1481a074f3189f, 128'h4af801b6f57b2ad54f0ce0d7786f0143, 32'sd16386);
        run_case(128'h241fddce883f42a369367f6dae321330, 128'h9f7ea58535590337177bcd9489f5f5cb, 32'sd1342);
        run_case(128'h97227fdd599e47d8f93cbcfff2b1903d, 128'h550618c682d2b857ca11fd50e269c012, -32'sd17028);
        run_case(128'h83c98b03b536625bc3e36acc69f11778, 128'h6a2a034fbf64100e969982a2af005bd, 32'sd3888);
        run_case(128'hf33ca0c045f81d5a8dce90656eea5fe4, 128'h98bd6b90fc680472c76050a17e003699, 32'sd8570);
        run_case(128'hb6922891ae0f8919aac468dbd57cab61, 128'h6accba677eb6f9933559d038abb73ae6, -32'sd59502);
        run_case(128'h221ad0ad5be9f8ff2ab48bc54931fcfd, 128'h2708d63caf613df73fb22c435fe6c61f, -32'sd6238);
        run_case(128'hbb20a8e930740e7284b5d39cfc36c65e, 128'h15e3f545e89318445cf4dbaf5d797083, -32'sd21531);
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
        $display("EVAL_PASS latency=%0d interval=%0d cases=%0d", latency, latency+1, checks);
        $finish;
    end
    initial begin
        #670320; $fatal(1, "Harness watchdog");
    end
endmodule
