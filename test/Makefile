# Run from test/. Relative paths also work for a checkout with spaces in its name.
SIM ?= icarus
FST ?= -fst
TOPLEVEL_LANG ?= verilog
SRC_DIR = ../src
SRAM_DIR = ../reports/local/pdk-sram
SRAM_SOURCES = $(SRAM_DIR)/RM_IHPSG13_1P_core_behavioral_bm_bist.v \
               $(SRAM_DIR)/RM_IHPSG13_1P_512x32_c2_bm_bist.v
COMPILE_ARGS += -DFUNCTIONAL -DSIM
VERILOG_SOURCES += $(SRAM_SOURCES)
CUSTOM_COMPILE_DEPS += verify-sram ../info.yaml Makefile

ifneq ($(GATES),yes)

# Tiny Tapeout and RTL simulation use the same source list. This reads the
# template's one-file-per-line YAML sequence without a second Python dependency.
PROJECT_SOURCES := $(shell awk '/^  source_files:/ {src=1; next} src && /^    - / {gsub(/"/,"",$$2); print $$2; next} src {exit}' ../info.yaml)
ifeq ($(strip $(PROJECT_SOURCES)),)
$(error Missing project.source_files in ../info.yaml)
endif
SIM_BUILD = sim_build/rtl
PROJECT_RTL := $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
VERILOG_SOURCES += $(PROJECT_RTL)

else

# The pinned Tiny Tapeout action supplies the unpowered submission netlist.
# Only it, the functional SRAM views and the PDK cell models enter this build.
SIM_BUILD = sim_build/gl
COMPILE_ARGS += -DGL_TEST
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/verilog/sg13cmos5l_io.v
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v

VERILOG_SOURCES += gate_level_netlist.v

endif

VERILOG_SOURCES += tb.v
COCOTB_TOPLEVEL = tb
COCOTB_TEST_MODULES = test

include $(shell cocotb-config --makefiles)/Makefile.sim

ifneq ($(GATES),yes)
# Use the same manifest as synthesis, with the macro declaration in sram_bb.v.
# The TT wrapper and macro have fixed module names different from their filenames.
.PHONY: lint
lint:
	verilator --lint-only --top-module tt_um_saiikishen_mpe --Wall \
		-Wno-DECLFILENAME -Werror-LATCH -Werror-MULTIDRIVEN $(PROJECT_RTL)
endif

# Check both Git blob hashes on every build, even on a previously populated cache.
# The order-only prerequisite also populates missing models on a fresh checkout.
.PHONY: verify-sram
verify-sram:
	python3 ../tools/fetch_sram_models.py $(if $(filter yes,$(OFFLINE)),--offline)

$(SRAM_SOURCES): | verify-sram
