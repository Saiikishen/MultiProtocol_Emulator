// SPDX-License-Identifier: Apache-2.0
// Mode-0, CS-framed serial transport. All state runs on the system clock.
`timescale 1ns/1ps
`default_nettype none

module mpe_spi_link (
    input wire clk,
    input wire rst_n,
    input wire spi_cs_n,
    input wire spi_sck,
    input wire spi_mosi,
    output wire spi_miso,
    input wire request_busy,
    output reg request_valid,
    output reg [343:0] request_bytes,
    output reg [5:0] request_length,
    output reg request_bad,
    input wire response_valid,
    input wire [311:0] response_bytes,
    output reg response_take
);
    localparam IGNORE_WINDOW=2'd0, REQUEST_WINDOW=2'd1, RESPONSE_WINDOW=2'd2;

    // Independent synchronizers are suitable only with the external setup,
    // hold and pulse-width contract. They do not support arbitrary SCK speed.
    (* async_reg = "true" *) reg [1:0] cs_sync;
    (* async_reg = "true" *) reg [1:0] sck_sync;
    (* async_reg = "true" *) reg [1:0] mosi_sync;
    reg cs_previous, sck_previous;
    reg active;
    reg [1:0] window_mode;
    reg [5:0] byte_count;
    reg [2:0] bit_count;      /* verilator lint_off UNUSEDSIGNAL */
    reg [7:0] receive_shift;  /* verilator lint_on UNUSEDSIGNAL */
    reg first_zero;
    reg overflow;
    reg miso_bit;
    integer request_index;

    wire [7:0] received_byte = {receive_shift[6:0], mosi_sync[1]}; // The final bit comes from synchronized MOSI.
    wire [5:0] response_index = byte_count - 6'd1;
    wire [8:0] response_bit = {response_index, 3'b000} +
                             {6'd0, (3'd7 - bit_count)};

    // An output-only Tiny Tapeout lane cannot tri-state. It is zero while
    // deselected; a shared conventional MISO bus needs external gating.
    assign spi_miso = rst_n && !spi_cs_n ? miso_bit : 1'b0;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cs_sync <= 2'b11;
            sck_sync <= 2'b00;
            mosi_sync <= 2'b00;
            cs_previous <= 1'b1;
            sck_previous <= 1'b0;
        end else begin
            cs_sync <= {cs_sync[0], spi_cs_n};
            sck_sync <= {sck_sync[0], spi_sck};
            mosi_sync <= {mosi_sync[0], spi_mosi};
            cs_previous <= cs_sync[1];
            sck_previous <= sck_sync[1];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            active <= 1'b0;
            window_mode <= IGNORE_WINDOW;
            byte_count <= 0;
            bit_count <= 0;
            receive_shift <= 0;
            first_zero <= 1'b0;
            overflow <= 1'b0;
            miso_bit <= 1'b0;
            request_valid <= 1'b0;
            request_bytes <= 0;
            request_length <= 0;
            request_bad <= 1'b0;
            response_take <= 1'b0;
        end else begin
            request_valid <= 1'b0;
            response_take <= 1'b0;

            if (cs_previous && !cs_sync[1]) begin
                active <= 1'b1;
                byte_count <= 0;
                bit_count <= 0;
                receive_shift <= 0;
                first_zero <= 1'b0;
                overflow <= 1'b0;
                miso_bit <= 1'b0;
                // This decision is frozen until CS rises, even if the
                // controller produces a response partway through a window.
                // Pulses from the previous CS rise are consumed on this edge.
                // A one-cycle CS gap must neither overwrite the in-flight
                // request nor expose a reply that is being consumed.
                if (request_valid || response_take)
                    window_mode <= IGNORE_WINDOW;
                else if (response_valid)
                    window_mode <= RESPONSE_WINDOW;
                else if (request_busy)
                    window_mode <= IGNORE_WINDOW;
                else begin
                    window_mode <= REQUEST_WINDOW;
                    request_bytes <= 0;
                end
            end else if (!cs_previous && cs_sync[1]) begin
                active <= 1'b0;
                miso_bit <= 1'b0;
                if (active && window_mode==RESPONSE_WINDOW && first_zero &&
                    byte_count==6'd40 && bit_count==0 && !overflow)
                    response_take <= 1'b1;
                if (active && window_mode==REQUEST_WINDOW &&
                    !(byte_count!=0 && first_zero)) begin
                    request_valid <= 1'b1;
                    request_length <= byte_count;
                    request_bad <= overflow || bit_count!=0 || byte_count==0;
                end
                window_mode <= IGNORE_WINDOW;
            end else if (active && !cs_sync[1]) begin
                if (!sck_previous && sck_sync[1]) begin
                    receive_shift <= received_byte;
                    if (bit_count==3'd7) begin
                        bit_count <= 0;
                        if (byte_count==0)
                            first_zero <= received_byte==0;
                        if (window_mode==REQUEST_WINDOW)
                            for (request_index=0; request_index<43; request_index=request_index+1)
                                if (byte_count==request_index[5:0])
                                    request_bytes[request_index*8 +: 8] <= received_byte;
                        // Saturation prevents an extremely long window from
                        // wrapping into an apparently valid request/fetch.
                        if (byte_count<6'd44)
                            byte_count <= byte_count + 6'd1;
                        if (byte_count>=6'd43)
                            overflow <= 1'b1;
                    end else
                        bit_count <= bit_count + 3'd1;
                end
                if (sck_previous && !sck_sync[1]) begin
                    // Mode 0 changes MISO on falling edges. byte_count and
                    // bit_count describe the NEXT rising-edge sample here.
                    // Byte zero is always the zero marker/preamble.
                    if (window_mode==RESPONSE_WINDOW && first_zero &&
                        byte_count>=6'd1 && byte_count<=6'd39)
                        miso_bit <= response_bytes[response_bit];
                    else
                        miso_bit <= 1'b0;
                end
            end
        end
    end
endmodule

`default_nettype wire
