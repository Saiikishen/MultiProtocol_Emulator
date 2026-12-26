// SPDX-License-Identifier: Apache-2.0
// Validated host packets to the synchronous dual-core control/memory ports.
`timescale 1ns/1ps
`default_nettype none

module mpe_host_controller (
    input wire clk,
    input wire rst_n,
    input wire request_valid,
    input wire [343:0] request_bytes,
    input wire [5:0] request_length,
    input wire request_bad,
    output wire request_busy,
    output reg response_valid,
    output reg [311:0] response_bytes,
    input wire response_take,
    input wire [31:0] timestamp,

    output reg control_req,
    output reg [2:0] control_op,
    output reg [1:0] control_core,
    output reg [31:0] control_value,
    input wire control_ack,
    input wire control_error,
    output reg host_req,
    output reg [1:0] host_core,
    output reg host_write,
    output reg host_data_space,
    output reg [15:0] host_addr,
    output reg [31:0] host_wdata,
    input wire host_ack,
    input wire host_error,             /* verilator lint_off UNUSEDSIGNAL */
    input wire [31:0] host_rdata,      // Only READ_DATA reads memory and it returns bits 15:0.
    /* verilator lint_on UNUSEDSIGNAL */
    input wire [1:0] running,
    input wire [1:0] program_valid,
    input wire [1:0] upload_active,
    input wire [17:0] loaded_words,
    input wire [5:0] phase,
    input wire [33:0] pc,
    input wire [15:0] out_latch,
    input wire [15:0] output_enable,
    input wire [15:0] owner_mask,
    input wire [15:0] open_drain_mask,
    input wire [3:0] wait_result,
    input wire [3:0] mailbox_counts,
    input wire [1:0] snapshot_valid,
    input wire [7:0] snapshot_cause,
    input wire [33:0] snapshot_pc,
    input wire [63:0] snapshot_timestamp,
    input wire [15:0] snapshot_pins,
    input wire [7:0] snapshot_mailbox_counts,

    // A zero enable mask means unconfigured. The other four bits of
    // configuration byte 1 are reserved on the wire and never stored.
    output reg [91:0] monitor_config,
    output reg monitor_armed,
    output reg monitor_ack,
    input wire record_valid,
    input wire [1:0] record_rule,
    input wire [2:0] record_hits,
    input wire [16:0] record_interval,
    input wire [31:0] record_timestamp,
    input wire [7:0] record_pins,
    input wire [33:0] record_pc,
    input wire [5:0] record_phase,
    input wire [1:0] record_running,
    input wire [3:0] record_mailbox_counts
);
    localparam IDLE=4'd0, FRAME_CHECK=4'd1, REQUEST_CRC=4'd2,
               DISPATCH=4'd3, CONTROL_WAIT=4'd4, IMAGE_CRC_RUN=4'd5,
               MEMORY_ISSUE=4'd6, MEMORY_WAIT=4'd7, READ_FINISH=4'd8,
               RESPONSE_CRC=4'd9, RESPONSE_FINISH=4'd10, RESPONSE_WAIT=4'd11;
    localparam OK=8'd0, BAD_FRAME=8'd1, BAD_CRC=8'd2, BAD_COMMAND=8'd3,
               BAD_CORE=8'd4, BAD_FIELDS=8'd5, CORE_RUNNING=8'd6,
               ADDRESS_RANGE=8'd7, BAD_COUNT=8'd8, NO_UPLOAD=8'd9,
               UPLOAD_ORDER=8'd10, UPLOAD_INCOMPLETE=8'd11, IMAGE_CRC=8'd12,
               NO_PROGRAM=8'd13, PIN_CONFLICT=8'd14, INTERNAL_ERROR=8'd16;
    localparam INFO=8'h00, STATUS=8'h01, BEGIN_PROGRAM=8'h10,
               WRITE_PROGRAM=8'h11, COMMIT_PROGRAM=8'h12, PROGRAM_STATUS=8'h13,
               WRITE_DATA=8'h20, READ_DATA=8'h21, CONFIG_PINS=8'h30,
               START=8'h31, STOP=8'h32, START_BOTH=8'h33,
               READ_SNAPSHOT=8'h40, ACK_SNAPSHOT=8'h41, READ_SNAPSHOT_EXT=8'h42,
               MAILBOX_STATUS=8'h50, CLEAR_MAILBOXES=8'h51,
               CONFIG_MONITOR=8'h60, ARM_MONITOR=8'h61,
               READ_MONITOR=8'h62, ACK_MONITOR=8'h63;

    reg [3:0] state;
    // The link owns the request register. It holds all bytes from the valid
    // pulse through processing and response fetch, including a same-cycle
    // CS reassertion. Standalone producers must honor the same contract.
    wire [343:0] packet = request_bytes;
    reg [5:0] packet_length;
    reg packet_bad;
    reg [7:0] response_sequence;
    reg [5:0] crc_index;
    reg [15:0] crc;
    reg [15:0] next_image_crc;
    reg [5:0] response_length;
    reg [4:0] word_index;
    reg [3:0] response_deadline;
    reg [1:0] tracking_active;
    reg [8:0] expected_words [0:1];
    reg [8:0] accepted_words [0:1];
    reg [15:0] image_crc [0:1];

    wire [7:0] command = packet[24 +: 8];
    wire [7:0] target = packet[32 +: 8];
    wire selected = target[0];
    wire [15:0] address = packet[40 +: 16];
    wire [7:0] count = packet[56 +: 8];
    wire [7:0] payload_length = packet[64 +: 8];
    wire [31:0] first_payload = packet[72 +: 32];
    wire [16:0] range_end = {1'b0,address} + {9'd0,count};
    wire has_upload = tracking_active[selected] && upload_active[selected];
    wire [8:0] selected_length = selected ? loaded_words[17:9] : loaded_words[8:0];
    wire [7:0] peer_owner = selected ? owner_mask[7:0] : owner_mask[15:8];
    wire shape_empty = address==0 && count==0 && payload_length==0;
    wire monitor_command = command==CONFIG_MONITOR || command==ARM_MONITOR ||
                           command==READ_MONITOR || command==ACK_MONITOR;
    wire global_command = command==INFO || command==START_BOTH || monitor_command ||
                          command==MAILBOX_STATUS || command==CLEAR_MAILBOXES;
    wire monitor_configured = |monitor_config[10:8];
    wire [95:0] settings = packet[72 +: 96];
    wire settings_valid = settings[2:0]!=settings[5:3] && settings[10:8]!=0 &&
                          settings[15:12]==0 && !(settings[11] && settings[6]) &&
                          settings[31:16]<=settings[47:32] && settings[63:48]<=settings[79:64];

    function [15:0] crc_byte;
        input [15:0] old_crc;
        input [7:0] data;
        reg [15:0] value;
        integer bit_index;
        begin
            value = old_crc ^ {8'd0,data};
            for (bit_index=0; bit_index<8; bit_index=bit_index+1)
                value = (value >> 1) ^ (value[0] ? 16'ha001 : 16'd0);
            crc_byte = value;
        end
    endfunction

    // One byte per system edge, sharing the CRC datapath between request,
    // rolling image and response checks. No unrolled whole-packet CRC chain.
    wire [7:0] crc_data = state==RESPONSE_CRC ? response_bytes[crc_index*8 +: 8] :
                          state==IMAGE_CRC_RUN ? packet[(crc_index+6'd9)*8 +: 8] :
                          packet[crc_index*8 +: 8];
    wire [15:0] crc_next = crc_byte(crc,crc_data);
    assign request_busy = state!=IDLE || response_valid;

    // Validation is completed before any bus request. Ordering deliberately
    // matches the byte-level oracle, including CORE_RUNNING before mutation
    // command field checks and core 0 before core 1 for START_BOTH.
    reg known_command;
    reg [7:0] validation_status;
    always @* begin
        known_command = 1'b1;
        case (command)
            INFO, STATUS, BEGIN_PROGRAM, WRITE_PROGRAM, COMMIT_PROGRAM,
            PROGRAM_STATUS, WRITE_DATA, READ_DATA, CONFIG_PINS, START,
            STOP, START_BOTH, READ_SNAPSHOT, READ_SNAPSHOT_EXT, ACK_SNAPSHOT,
            MAILBOX_STATUS, CLEAR_MAILBOXES, CONFIG_MONITOR, ARM_MONITOR,
            READ_MONITOR, ACK_MONITOR: ;
            default: known_command = 1'b0;
        endcase
        validation_status = OK;
        if (!known_command)
            validation_status = BAD_COMMAND;
        else if (global_command ? target!=8'hff : target>1)
            validation_status = BAD_CORE;
        else if (command==CONFIG_MONITOR) begin
            if (address!=0 || count!=0 || payload_length!=12 || monitor_armed || !settings_valid)
                validation_status = BAD_FIELDS;
        end else if (command==ARM_MONITOR) begin
            if (address!=0 || count!=0 || payload_length!=1 || first_payload[7:0]>1 ||
                (first_payload[0] && !monitor_configured)) validation_status = BAD_FIELDS;
        end else if (command==INFO || command==MAILBOX_STATUS || command==CLEAR_MAILBOXES ||
                     command==READ_MONITOR || command==ACK_MONITOR) begin
            if (!shape_empty) validation_status = BAD_FIELDS;
            else if (command==CLEAR_MAILBOXES && running!=0) validation_status = CORE_RUNNING;
        end else if (command==START_BOTH) begin
            if (address!=0 || count!=0 || payload_length!=4) validation_status = BAD_FIELDS;
            else if (running[0]) validation_status = CORE_RUNNING;
            else if (!program_valid[0]) validation_status = NO_PROGRAM;
            else if ({1'b0,first_payload[15:0]}>={8'd0,loaded_words[8:0]}) validation_status = ADDRESS_RANGE;
            else if (running[1]) validation_status = CORE_RUNNING;
            else if (!program_valid[1]) validation_status = NO_PROGRAM;
            else if ({1'b0,first_payload[31:16]}>={8'd0,loaded_words[17:9]}) validation_status = ADDRESS_RANGE;
        end else if (command==STATUS || command==PROGRAM_STATUS ||
                     command==READ_SNAPSHOT || command==READ_SNAPSHOT_EXT ||
                     command==ACK_SNAPSHOT || command==STOP) begin
            if (!shape_empty) validation_status = BAD_FIELDS;
        end else if (running[selected])
            validation_status = CORE_RUNNING;
        else begin
            case (command)
                BEGIN_PROGRAM: begin
                    if (address!=0 || count!=0 || payload_length!=4) validation_status = BAD_FIELDS;
                    else if (first_payload==0 || first_payload>256) validation_status = BAD_COUNT;
                end
                WRITE_PROGRAM: begin
                    if (count==0 || count>8) validation_status = BAD_COUNT;
                    else if ({2'd0,payload_length}!={count,2'd0}) validation_status = BAD_FIELDS;
                    else if (!has_upload) validation_status = NO_UPLOAD;
                    else if ({1'b0,address}!={8'd0,accepted_words[selected]}) validation_status = UPLOAD_ORDER;
                    else if (range_end>{8'd0,expected_words[selected]}) validation_status = ADDRESS_RANGE;
                end
                COMMIT_PROGRAM: begin
                    if (address!=0 || count!=0 || payload_length!=2) validation_status = BAD_FIELDS;
                    else if (!has_upload) validation_status = NO_UPLOAD;
                    else if (accepted_words[selected]!=expected_words[selected]) validation_status = UPLOAD_INCOMPLETE;
                    else if (first_payload[15:0]!=image_crc[selected]) validation_status = IMAGE_CRC;
                end
                WRITE_DATA, READ_DATA: begin
                    if (count==0 || count>16) validation_status = BAD_COUNT;
                    else if ((command==READ_DATA && payload_length!=0) ||
                             (command==WRITE_DATA && {1'b0,payload_length}!={count,1'b0}))
                        validation_status = BAD_FIELDS;
                    else if (range_end>17'd256) validation_status = ADDRESS_RANGE;
                end
                CONFIG_PINS: begin
                    if (address!=0 || count!=0 || payload_length!=2) validation_status = BAD_FIELDS;
                    else if ((first_payload[15:8] & ~first_payload[7:0])!=0) validation_status = BAD_FIELDS;
                    else if ((first_payload[7:0] & peer_owner)!=0) validation_status = PIN_CONFLICT;
                end
                START: begin
                    if (count!=0 || payload_length!=0) validation_status = BAD_FIELDS;
                    else if (!program_valid[selected]) validation_status = NO_PROGRAM;
                    else if ({1'b0,address}>={8'd0,selected_length}) validation_status = ADDRESS_RANGE;
                end
                default: validation_status = BAD_COMMAND;
            endcase
        end
    end

    task make_response;
        input [7:0] result;
        input [5:0] length;
        input [255:0] payload;
        begin
            response_bytes <= {16'd0,payload,{2'd0,length},result,response_sequence,8'h01,8'h5a};
            response_length <= length;
            response_valid <= 1'b0;
            crc <= 16'hffff;
            crc_index <= 0;
            state <= RESPONSE_CRC;
        end
    endtask

    task issue_control;
        input [2:0] operation;
        input [1:0] core;
        input [31:0] value;
        begin
            control_req <= 1'b1;
            control_op <= operation;
            control_core <= core;
            control_value <= value;
            response_deadline <= 0;
            state <= CONTROL_WAIT;
        end
    endtask

    task internal_error;
        begin
            // Unexpected downstream faults cannot roll back writes already
            // acknowledged. Require a new BEGIN after any upload bus failure.
            if (target<=1 && (command==BEGIN_PROGRAM || command==WRITE_PROGRAM || command==COMMIT_PROGRAM))
                tracking_active[selected] <= 1'b0;
            make_response(INTERNAL_ERROR,0,0);
        end
    endtask
    /* verilator lint_off BLKSEQ */    // Scratch value built and passed to make_response on the same edge.
    reg [255:0] captured_payload;      /* verilator lint_on BLKSEQ */
    integer core_index, read_index, crc_offset;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= IDLE;
            packet_length <= 0;
            packet_bad <= 0;
            response_sequence <= 8'hff;
            crc_index <= 0;
            crc <= 16'hffff;
            next_image_crc <= 16'hffff;
            response_length <= 0;
            response_valid <= 0;
            response_bytes <= 0;
            word_index <= 0;
            response_deadline <= 0;
            captured_payload = 0;
            tracking_active <= 0;
            monitor_config <= 0;
            monitor_armed <= 0;
            monitor_ack <= 0;
            control_req <= 0;
            control_op <= 0;
            control_core <= 0;
            control_value <= 0;
            host_req <= 0;
            host_core <= 0;
            host_write <= 0;
            host_data_space <= 0;
            host_addr <= 0;
            host_wdata <= 0;
            for (core_index=0; core_index<2; core_index=core_index+1) begin
                expected_words[core_index] <= 0;
                accepted_words[core_index] <= 0;
                image_crc[core_index] <= 16'hffff;
            end
        end else begin
            control_req <= 0;
            host_req <= 0;
            monitor_ack <= 0;
            case (state)
                IDLE: if (request_valid) begin
                    packet_length <= request_length;
                    packet_bad <= request_bad;
                    response_sequence <= request_length>=3 ? request_bytes[16 +: 8] : 8'hff;
                    state <= FRAME_CHECK;
                end
                FRAME_CHECK: begin
                    if (packet_bad || packet_length<11 || packet_length>43 ||
                        packet[7:0]!=8'ha5 || packet[15:8]!=8'h01 || payload_length>32 ||
                        {2'd0,packet_length}!=(8'd11+payload_length))
                        make_response(BAD_FRAME,0,0);
                    else begin
                        crc <= 16'hffff;
                        crc_index <= 0;
                        state <= REQUEST_CRC;
                    end
                end
                REQUEST_CRC: begin
                    crc <= crc_next;
                    if (crc_index==packet_length-6'd3) begin
                        if (crc_next!=packet[(packet_length-6'd2)*8 +: 16])
                            make_response(BAD_CRC,0,0);
                        else state <= DISPATCH;
                    end else crc_index <= crc_index+1'b1;
                end
                DISPATCH: begin
                    if (validation_status!=OK)
                        make_response(validation_status,0,0);
                    else begin
                        captured_payload = 0;
                        case (command)
                            INFO: begin
                                captured_payload[0 +: 64] = 64'h1008020204200201;
                                captured_payload[64 +: 32] = 32'd256;
                                captured_payload[96 +: 32] = 32'd256;
                                make_response(OK,16,captured_payload);
                            end
                            CONFIG_MONITOR: begin
                                monitor_config <= {settings[95:16],settings[11:0]};
                                make_response(OK,0,0);
                            end
                            ARM_MONITOR: begin
                                monitor_armed <= first_payload[0];
                                make_response(OK,0,0);
                            end
                            ACK_MONITOR: begin
                                // The record consumes this pulse on the next
                                // sampling edge, before READY can be asserted.
                                monitor_ack <= 1'b1;
                                make_response(OK,0,0);
                            end
                            READ_MONITOR: begin
                                // Empty records already read zero. Include live
                                // state in byte 23 even when the slot is empty.
                                captured_payload[0 +: 1] = record_valid;
                                captured_payload[8 +: 2] = record_rule;
                                captured_payload[16 +: 3] = record_hits;
                                captured_payload[24 +: 8] = record_pins;
                                captured_payload[32 +: 17] = record_interval;
                                captured_payload[64 +: 32] = record_timestamp;
                                captured_payload[96 +: 17] = record_pc[16:0];
                                captured_payload[128 +: 17] = record_pc[33:17];
                                captured_payload[160 +: 6] = record_phase;
                                captured_payload[168 +: 2] = record_running;
                                captured_payload[176 +: 4] = record_mailbox_counts;
                                captured_payload[184 +: 2] = {monitor_armed,monitor_configured};
                                make_response(OK,24,captured_payload);
                            end
                            MAILBOX_STATUS: begin
                                // A single observation edge for both lanes, indexed by sender.
                                captured_payload[0 +: 8] = {6'd0,mailbox_counts[1:0]};
                                captured_payload[8 +: 8] = {6'd0,mailbox_counts[3:2]};
                                make_response(OK,2,captured_payload);
                            end
                            STATUS: begin
                                captured_payload[0 +: 8] = {7'd0,running[selected]};
                                captured_payload[8 +: 8] = {7'd0,program_valid[selected]};
                                captured_payload[16 +: 8] = {5'd0,phase[selected*3 +: 3]};
                                captured_payload[24 +: 8] = {6'd0,wait_result[selected*2 +: 2]};
                                captured_payload[32 +: 32] = {15'd0,pc[selected*17 +: 17]};
                                captured_payload[64 +: 32] = {23'd0,selected_length};
                                captured_payload[96 +: 32] = timestamp;
                                captured_payload[128 +: 8] = owner_mask[selected*8 +: 8];
                                captured_payload[136 +: 8] = open_drain_mask[selected*8 +: 8];
                                captured_payload[144 +: 8] = out_latch[selected*8 +: 8];
                                captured_payload[152 +: 8] = output_enable[selected*8 +: 8];
                                captured_payload[160 +: 8] = {7'd0,has_upload};
                                captured_payload[168 +: 8] = {7'd0,snapshot_valid[selected]};
                                make_response(OK,24,captured_payload);
                            end
                            PROGRAM_STATUS: begin
                                captured_payload[64 +: 16] = 16'hffff;
                                if (has_upload) begin
                                    captured_payload[0 +: 32] = {23'd0,expected_words[selected]};
                                    captured_payload[32 +: 32] = {23'd0,accepted_words[selected]};
                                    captured_payload[64 +: 16] = image_crc[selected];
                                end
                                make_response(OK,10,captured_payload);
                            end
                            READ_SNAPSHOT, READ_SNAPSHOT_EXT: begin
                                if (snapshot_valid[selected]) begin
                                    captured_payload[0 +: 8] = 8'd1;
                                    captured_payload[8 +: 8] = {4'd0,snapshot_cause[selected*4 +: 4]};
                                    captured_payload[16 +: 8] = {7'd0,selected};
                                    captured_payload[24 +: 8] = snapshot_pins[selected*8 +: 8];
                                    captured_payload[32 +: 32] = {15'd0,snapshot_pc[selected*17 +: 17]};
                                    captured_payload[64 +: 32] = snapshot_timestamp[selected*32 +: 32];
                                    if (command==READ_SNAPSHOT_EXT) begin
                                        captured_payload[96 +: 2] = snapshot_mailbox_counts[selected*4 +: 2];
                                        captured_payload[104 +: 2] = snapshot_mailbox_counts[selected*4+2 +: 2];
                                    end
                                end
                                make_response(OK,command==READ_SNAPSHOT_EXT ? 6'd14 : 6'd12,captured_payload);
                            end
                            BEGIN_PROGRAM: issue_control(3'd0,{1'b0,selected},0);
                            COMMIT_PROGRAM: issue_control(3'd1,{1'b0,selected},{23'd0,expected_words[selected]});
                            CONFIG_PINS: issue_control(3'd2,{1'b0,selected},{16'd0,first_payload[15:0]});
                            START: issue_control(3'd3,{1'b0,selected},{16'd0,address});
                            STOP: issue_control(3'd4,{1'b0,selected},0);
                            ACK_SNAPSHOT: issue_control(3'd5,{1'b0,selected},0);
                            START_BOTH: issue_control(3'd6,2'd3,first_payload);
                            CLEAR_MAILBOXES: issue_control(3'd7,2'd3,0);
                            WRITE_PROGRAM: begin
                                crc <= image_crc[selected];
                                crc_index <= 0;
                                state <= IMAGE_CRC_RUN;
                            end
                            WRITE_DATA, READ_DATA: begin
                                word_index <= 0;
                                // No pending response is visible during a read.
                                // Clear unused payload bytes for short replies.
                                if (command==READ_DATA) response_bytes <= 0;
                                state <= MEMORY_ISSUE;
                            end
                            default: make_response(BAD_COMMAND,0,0);
                        endcase
                    end
                end
                CONTROL_WAIT: begin
                    if (control_error) internal_error();
                    else if (control_ack) begin
                        if (command==BEGIN_PROGRAM) begin
                            tracking_active[selected] <= 1'b1;
                            expected_words[selected] <= first_payload[8:0];
                            accepted_words[selected] <= 0;
                            image_crc[selected] <= 16'hffff;
                        end else if (command==COMMIT_PROGRAM) begin
                            tracking_active[selected] <= 1'b0;
                            expected_words[selected] <= 0;
                            accepted_words[selected] <= 0;
                            image_crc[selected] <= 16'hffff;
                        end
                        make_response(OK,0,0);
                    end else if (response_deadline==15) internal_error();
                    else response_deadline <= response_deadline+1'b1;
                end
                IMAGE_CRC_RUN: begin
                    crc <= crc_next;
                    if ({2'd0,crc_index}+8'd1==payload_length) begin
                        next_image_crc <= crc_next;
                        word_index <= 0;
                        state <= MEMORY_ISSUE;
                    end else crc_index <= crc_index+1'b1;
                end
                MEMORY_ISSUE: begin
                    host_req <= 1'b1;
                    host_core <= {1'b0,selected};
                    host_write <= command!=READ_DATA;
                    host_data_space <= command!=WRITE_PROGRAM;
                    host_addr <= address+{11'd0,word_index};
                    if (command==WRITE_PROGRAM)
                        host_wdata <= packet[72+word_index*32 +: 32];
                    else
                        host_wdata <= {16'd0,packet[72+word_index*16 +: 16]};
                    response_deadline <= 0;
                    state <= MEMORY_WAIT;
                end
                MEMORY_WAIT: begin
                    if (host_error) internal_error();
                    else if (host_ack) begin
                        // Decode individual 16-bit slots without a wide variable shift.
                        if (command==READ_DATA)
                            for (read_index=0; read_index<16; read_index=read_index+1)
                                if (word_index==read_index[4:0])
                                    response_bytes[40+read_index*16 +: 16] <= host_rdata[15:0];
                        if ({3'd0,word_index}+8'd1==count) begin
                            if (command==WRITE_PROGRAM) begin
                                accepted_words[selected] <= accepted_words[selected]+{1'b0,count};
                                image_crc[selected] <= next_image_crc;
                                make_response(OK,0,0);
                            end else if (command==READ_DATA)
                                state <= READ_FINISH;
                            else make_response(OK,0,0);
                        end else begin
                            word_index <= word_index+1'b1;
                            state <= MEMORY_ISSUE;
                        end
                    end else if (response_deadline==15) internal_error();
                    else response_deadline <= response_deadline+1'b1;
                end
                // Keep the existing one-cycle boundary after the final ACK.
                READ_FINISH: make_response(OK,{count[4:0],1'b0},response_bytes[40 +: 256]);
                RESPONSE_CRC: begin
                    crc <= crc_next;
                    if (crc_index==response_length+6'd4)
                        state <= RESPONSE_FINISH;
                    else crc_index <= crc_index+1'b1;
                end
                RESPONSE_FINISH: begin
                    for (crc_offset=0; crc_offset<=32; crc_offset=crc_offset+1)
                        if (response_length==crc_offset[5:0])
                            response_bytes[(crc_offset+5)*8 +: 16] <= crc;
                    response_valid <= 1'b1;
                    state <= RESPONSE_WAIT;
                end
                RESPONSE_WAIT: if (response_take) begin
                    response_valid <= 1'b0;
                    state <= IDLE;
                end
                default: begin
                    // Illegal controller state must not issue a request.
                    tracking_active <= 0;
                    make_response(INTERNAL_ERROR,0,0);
                end
            endcase
        end
    end
endmodule

`default_nettype wire
