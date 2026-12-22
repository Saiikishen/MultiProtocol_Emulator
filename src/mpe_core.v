// SPDX-License-Identifier: Apache-2.0
// Provisional 31-operation engine. All inputs are synchronous to clk.
`timescale 1ns/1ps
`default_nettype none

module mpe_core (
    input wire clk,
    input wire rst_n,
    input wire [7:0] pins_in,
    input wire [31:0] timestamp,
    input wire [3:0] mailbox_counts,
    input wire [7:0] peer_owner_mask,
    input wire tx_ready,
    output wire tx_push,
    output wire [15:0] tx_data,
    input wire rx_valid,
    input wire [15:0] rx_data,
    output wire rx_pop,
    input wire control_req,
    input wire [2:0] control_op,
    input wire [31:0] control_value,
    output reg control_ack,
    output reg control_error,
    output reg running,
    output reg program_valid,
    output reg upload_active,
    output reg [8:0] loaded_words,
    output reg [2:0] phase,
    output reg [16:0] pc,
    output wire [127:0] registers,
    output reg [7:0] out_latch,
    output reg [7:0] output_enable,
    output reg [7:0] owner_mask,
    output reg [7:0] open_drain_mask,
    output reg [1:0] wait_result,
    output reg snapshot_valid,
    output reg [3:0] snapshot_cause,
    output reg [16:0] snapshot_pc,
    output reg [31:0] snapshot_timestamp,
    output reg [7:0] snapshot_pins,
    output reg [3:0] snapshot_mailbox_counts,
    output reg mem_req,
    output reg mem_write,
    output reg mem_data_space,
    output reg [15:0] mem_addr,
    output reg [31:0] mem_wdata,
    input wire mem_ack,
    input wire mem_error,
    input wire [31:0] mem_rdata
);
    localparam STOPPED=3'd0, FETCH=3'd1, EXEC=3'd2,
               LOAD=3'd3, WAITING=3'd4, SLEEPING=3'd5;
    localparam NONE=2'd0, EVENT=2'd1, TIMEOUT=2'd2;
    localparam SEND=8'h1d, RECV=8'h1e;
    // Wait kinds 0 and 1 encode the desired input level.
    localparam WAIT_SEND=2'd2, WAIT_RECV=2'd3;
    localparam BEGIN_IMAGE=3'd0, COMMIT_IMAGE=3'd1, CONFIG_PINS=3'd2,
               START=3'd3, STOP=3'd4, ACK_RECORD=3'd5;
    localparam WAIT_TIMEOUT=4'd1, PC_RANGE=4'd2, ILLEGAL_ENCODING=4'd3,
               DATA_RANGE=4'd4, OPEN_DRAIN_HIGH=4'd5, PIN_OWNERSHIP=4'd6,
               MEMORY_RESPONSE=4'd7, MAILBOX_FULL=4'd8, MAILBOX_EMPTY=4'd9;

    reg [15:0] regs [0:7];
    reg [15:0] remaining;
    reg [2:0] wait_index;
    reg [1:0] wait_kind;
    reg [2:0] load_register;
    integer i;
    genvar reg_index;
    generate
        for (reg_index=0; reg_index<8; reg_index=reg_index+1) begin : register_view
            assign registers[reg_index*16 +: 16] = regs[reg_index];
        end
    endgenerate

    wire [7:0] opcode = mem_rdata[31:24];
    wire [3:0] a = mem_rdata[23:20];
    wire [3:0] b = mem_rdata[19:16];
    wire [15:0] immediate = mem_rdata[15:0];
    // Preserve the operand throughout a wait without holding the SRAM read port.
    wire [2:0] operand = phase==WAITING ? wait_index : a[2:0];
    wire [15:0] ra = regs[operand];
    wire [15:0] rb = regs[b[2:0]];
    wire [7:0] pin_bit = 8'h01 << a[2:0];
    reg encoding_valid;
    reg branch_taken;
    reg control_valid;

    // Canonical field checks match emulator/isa.py, including every reserved bit.
    always @* begin
        encoding_valid = 1'b0;
        case (opcode)
            8'h00,8'h01,8'h1a: encoding_valid = (a==0 && b==0 && immediate==0);
            8'h02,8'h05,8'h08,8'h0b,SEND,RECV: encoding_valid = (!a[3] && b==0);
            8'h0c,8'h0d: encoding_valid = (!a[3] && b==0 && immediate<=16'd15);
            8'h03,8'h04,8'h06,8'h07,8'h09,8'h0a,8'h0e,8'h0f:
                encoding_valid = (!a[3] && !b[3] && immediate==0);
            8'h10,8'h11,8'h12: encoding_valid = (!a[3] && b==0 && immediate==0);
            8'h13,8'h17,8'h18,8'h19: encoding_valid = (a==0 && b==0);
            8'h14,8'h15: encoding_valid = (!a[3] && b==0);
            8'h16: encoding_valid = (!a[3] && b<=4'd1);
            8'h1b: encoding_valid = (!a[3] && b<=4'd2 && immediate==0);
            8'h1c: encoding_valid = (!a[3] && !b[3]);
            default: encoding_valid = 1'b0;
        endcase
        branch_taken = (opcode==8'h13) || (opcode==8'h14 && ra==0) ||
                       (opcode==8'h15 && ra!=0) ||
                       (opcode==8'h17 && wait_result==EVENT) ||
                       (opcode==8'h18 && wait_result==TIMEOUT) ||
                       (opcode==8'h1c && ra<rb);
    end

    always @* begin
        control_valid = 1'b0;
        case (control_op)
            BEGIN_IMAGE: control_valid = !running && control_value==0;
            COMMIT_IMAGE: control_valid = !running && upload_active &&
                control_value>=32'd1 && control_value<=32'd256;
            CONFIG_PINS: control_valid = !running && control_value[31:16]==0 &&
                ((control_value[15:8] & ~control_value[7:0])==0) &&
                ((control_value[7:0] & peer_owner_mask)==0);
            START: control_valid = !running && program_valid &&
                control_value[31:16]==0 && {1'b0,control_value[15:0]}<{8'd0,loaded_words};
            STOP,ACK_RECORD: control_valid = control_value==0;
            default: control_valid = 1'b0;
        endcase
    end
    wire accepted_control = control_req && control_valid;
    wire stopping = accepted_control && control_op==STOP;
    wire acknowledging = accepted_control && control_op==ACK_RECORD;

    // A transfer is accepted only on a live, valid EXEC or a pending wait.
    // Both ready signals come from pre-edge FIFO counts, never the peer's request.
    wire [1:0] condition = phase==WAITING ? wait_kind :
                           opcode==SEND ? WAIT_SEND :
                           opcode==RECV ? WAIT_RECV : {1'b0,b[0]};
    wire can_transfer = rst_n && running && !stopping &&
        (phase==WAITING || (phase==EXEC && mem_ack && !mem_error && encoding_valid));
    assign tx_data = ra;
    assign tx_push = can_transfer && condition==WAIT_SEND && tx_ready;
    assign rx_pop = can_transfer && condition==WAIT_RECV && rx_valid;

    // Gate a canceled store before its sampling edge; clearing running by NBA
    // alone would still allow the old EXEC request to write the SRAM.
    always @* begin
        mem_req = 1'b0;
        mem_write = 1'b0;
        mem_data_space = 1'b0;
        mem_addr = pc[15:0];
        mem_wdata = {16'd0,ra};
        if (rst_n && running && !stopping) begin
            if (phase==FETCH && program_valid && pc<{8'd0,loaded_words}) begin
                mem_req = 1'b1;
            end else if (phase==EXEC && mem_ack && !mem_error && encoding_valid &&
                         (opcode==8'h0e || opcode==8'h0f) && rb[15:8]==0) begin
                mem_req = 1'b1;
                mem_write = (opcode==8'h0f);
                mem_data_space = 1'b1;
                mem_addr = rb;
            end
        end
    end

    task clear_pending;
        begin
            remaining <= 0;
            wait_index <= 0;
            wait_kind <= 0;
            load_register <= 0;
        end
    endtask

    task finish_instruction;
        begin
            pc <= pc + 17'd1;
            phase <= FETCH;
            clear_pending;
        end
    endtask

    task capture;
        input [3:0] cause;
        begin
            // A host acknowledgment clears the old record before this edge's
            // new event; same-edge capture wins over that acknowledgment.
            if (!snapshot_valid || acknowledging) begin
                snapshot_valid <= 1'b1;
                snapshot_cause <= cause;
                snapshot_pc <= pc;
                snapshot_timestamp <= timestamp;
                snapshot_pins <= pins_in;
                // Both FIFOs update on this edge. Capture their pre-transfer
                // counts in sender order, just as the readiness checks see them.
                snapshot_mailbox_counts <= mailbox_counts;
            end
        end
    endtask

    task fatal_fault;
        input [3:0] cause;
        begin
            capture(cause);
            running <= 1'b0;
            phase <= STOPPED;
            output_enable <= 0;
            clear_pending;
        end
    endtask

    // EXEC checks the event immediately. For a blocked operation, N additional
    // samples follow, including the deadline. Only a successful RECV writes Rd.
    task check_wait;
        begin
            if (tx_push || rx_pop || (!condition[1] && pins_in[operand]==condition[0])) begin
                if (rx_pop) regs[operand] <= rx_data;
                wait_result <= EVENT;
                finish_instruction;
            end else if (phase==WAITING ? remaining==16'd1 : immediate==0) begin
                wait_result <= TIMEOUT;
                case (condition)
                    WAIT_SEND: capture(MAILBOX_FULL);
                    WAIT_RECV: capture(MAILBOX_EMPTY);
                    default: capture(WAIT_TIMEOUT);
                endcase
                finish_instruction;
            end else if (phase==WAITING) begin
                remaining <= remaining-16'd1;
            end else begin
                wait_result <= NONE;
                remaining <= immediate;
                wait_index <= operand;
                wait_kind <= condition;
                phase <= WAITING;
            end
        end
    endtask

    task clear_snapshot;
        begin
            snapshot_valid <= 1'b0;
            snapshot_cause <= 0;
            snapshot_pc <= 0;
            snapshot_timestamp <= 0;
            snapshot_pins <= 0;
            snapshot_mailbox_counts <= 0;
        end
    endtask

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            control_ack <= 0;
            control_error <= 0;
            running <= 0;
            program_valid <= 0;
            upload_active <= 0;
            loaded_words <= 0;
            phase <= STOPPED;
            pc <= 0;
            out_latch <= 0;
            output_enable <= 0;
            owner_mask <= 0;
            open_drain_mask <= 0;
            wait_result <= NONE;
            clear_pending;
            clear_snapshot;
            for (i=0; i<8; i=i+1) regs[i] <= 0;
        end else begin
            control_ack <= accepted_control;
            control_error <= control_req && !control_valid;
            if (acknowledging) clear_snapshot;

            if (accepted_control && control_op!=ACK_RECORD) begin
                case (control_op)
                    BEGIN_IMAGE: begin
                        program_valid <= 0;
                        upload_active <= 1;
                        loaded_words <= 0;
                        phase <= STOPPED;
                        output_enable <= 0;
                        clear_pending;
                    end
                    COMMIT_IMAGE: begin
                        program_valid <= 1;
                        upload_active <= 0;
                        loaded_words <= control_value[8:0];
                        pc <= 0;
                        phase <= STOPPED;
                        output_enable <= 0;
                        wait_result <= NONE;
                        clear_pending;
                        for (i=0; i<8; i=i+1) regs[i] <= 0;
                    end
                    CONFIG_PINS: begin
                        owner_mask <= control_value[7:0];
                        open_drain_mask <= control_value[15:8];
                        output_enable <= 0;
                    end
                    START: begin
                        pc <= {1'b0,control_value[15:0]};
                        running <= 1;
                        phase <= FETCH;
                        wait_result <= NONE;
                        clear_pending;
                    end
                    STOP: begin
                        running <= 0;
                        phase <= STOPPED;
                        output_enable <= 0;
                        clear_pending;
                    end
                    default: begin end
                endcase
            end else if (running) begin
                case (phase)
                    FETCH: begin
                        if (!program_valid || pc>={8'd0,loaded_words}) fatal_fault(PC_RANGE);
                        else phase <= EXEC;
                    end
                    LOAD: begin
                        if (!mem_ack || mem_error) fatal_fault(MEMORY_RESPONSE);
                        else begin
                            regs[load_register] <= mem_rdata[15:0];
                            finish_instruction;
                        end
                    end
                    WAITING: check_wait;
                    SLEEPING: begin
                        if (remaining==16'd1) finish_instruction;
                        else remaining <= remaining-16'd1;
                    end
                    EXEC: begin
                        if (!mem_ack || mem_error) fatal_fault(MEMORY_RESPONSE);
                        else if (!encoding_valid) fatal_fault(ILLEGAL_ENCODING);
                        else begin
                            // Ordinary instructions advance unless an operation
                            // below replaces completion with a wait/load/fault.
                            case (opcode)
                                8'h00: finish_instruction;
                                8'h01: begin
                                    running <= 0;
                                    phase <= STOPPED;
                                    output_enable <= 0;
                                    clear_pending;
                                end
                                8'h02: begin regs[a[2:0]] <= immediate; finish_instruction; end
                                8'h03: begin regs[a[2:0]] <= rb; finish_instruction; end
                                8'h04: begin regs[a[2:0]] <= ra+rb; finish_instruction; end
                                8'h05: begin regs[a[2:0]] <= ra+immediate; finish_instruction; end
                                8'h06: begin regs[a[2:0]] <= ra-rb; finish_instruction; end
                                8'h07: begin regs[a[2:0]] <= ra&rb; finish_instruction; end
                                8'h08: begin regs[a[2:0]] <= ra&immediate; finish_instruction; end
                                8'h09: begin regs[a[2:0]] <= ra|rb; finish_instruction; end
                                8'h0a: begin regs[a[2:0]] <= ra^rb; finish_instruction; end
                                8'h0b: begin regs[a[2:0]] <= ra^immediate; finish_instruction; end
                                8'h0c: begin regs[a[2:0]] <= ra<<immediate[3:0]; finish_instruction; end
                                8'h0d: begin regs[a[2:0]] <= ra>>immediate[3:0]; finish_instruction; end
                                8'h0e,8'h0f: begin
                                    if (rb[15:8]!=0) fatal_fault(DATA_RANGE);
                                    else if (opcode==8'h0e) begin
                                        load_register <= a[2:0];
                                        phase <= LOAD;
                                    end else finish_instruction;
                                end
                                8'h10: begin regs[a[2:0]] <= {8'd0,pins_in}; finish_instruction; end
                                8'h11: begin
                                    if ((ra[7:0]&output_enable&open_drain_mask)!=0)
                                        fatal_fault(OPEN_DRAIN_HIGH);
                                    else begin out_latch <= ra[7:0]; finish_instruction; end
                                end
                                8'h12: begin
                                    if ((ra[7:0]&~owner_mask)!=0) fatal_fault(PIN_OWNERSHIP);
                                    else if ((ra[7:0]&out_latch&open_drain_mask)!=0)
                                        fatal_fault(OPEN_DRAIN_HIGH);
                                    else begin output_enable <= ra[7:0]; finish_instruction; end
                                end
                                8'h13,8'h14,8'h15,8'h17,8'h18,8'h1c: begin
                                    if (branch_taken && {1'b0,immediate}>={8'd0,loaded_words})
                                        fatal_fault(PC_RANGE);
                                    else begin
                                        finish_instruction;
                                        if (branch_taken) pc <= {1'b0,immediate};
                                    end
                                end
                                8'h16,SEND,RECV: check_wait;
                                8'h19: begin
                                    if (immediate==0) finish_instruction;
                                    else begin remaining <= immediate; phase <= SLEEPING; end
                                end
                                8'h1a: begin clear_snapshot; finish_instruction; end
                                8'h1b: begin
                                    if ((owner_mask&pin_bit)==0) fatal_fault(PIN_OWNERSHIP);
                                    else if (b==1 && (open_drain_mask&pin_bit)!=0)
                                        fatal_fault(OPEN_DRAIN_HIGH);
                                    else begin
                                        if (b==2) output_enable <= output_enable&~pin_bit;
                                        else begin
                                            out_latch <= b==1 ? out_latch|pin_bit : out_latch&~pin_bit;
                                            output_enable <= output_enable|pin_bit;
                                        end
                                        finish_instruction;
                                    end
                                end
                                default: fatal_fault(ILLEGAL_ENCODING);
                            endcase
                        end
                    end
                    default: fatal_fault(ILLEGAL_ENCODING);
                endcase
            end
        end
    end
endmodule

`default_nettype wire
